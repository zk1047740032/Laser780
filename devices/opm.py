"""功率计 Modbus-RTU 通信层（v2）

OpmBus = 一个主站（一个 COM 口）+ 固定 8 个通道。
全局通道号 CH = (主站号-1)*8 + 从站地址，由软件计算，硬件保持出厂地址 1~8。
协议：docs/功率计协议.md —— 大端字节序、CRC 低字节在前、严格一问一答、
发送前清接收缓冲；无应答只可能是接线/波特率/地址/CRC 问题（从站静默丢弃）。
"""

import math
import struct
import threading
import time

REG_DEV_TYPE = 0x00
REG_SLAVE_ADDR = 0x02
REG_DEV_SN = 0x16
REG_WAVELENGTH = 0x28
REG_POWER = 0x29


def crc16(data: bytes) -> bytes:
    """Modbus CRC-16（多项式 0xA001、初值 0xFFFF），返回低字节在前"""
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return bytes([crc & 0xFF, crc >> 8])


class OpmChannel:
    """单路通道模型：配置（启用/阈值/SN 绑定）+ 实时状态（功率/在线）"""

    def __init__(self, master, addr):
        self.master = master          # 主站号 1~4
        self.addr = addr              # 从站地址 1~8
        self.sn = None                # 登记的 SN（自检学习/核对用）
        self.enabled = True
        self.threshold_mw = None      # None → 继承全局阈值
        self.power_mw = None          # 最近一次读数（mW）
        self.online = False           # 最近一次读取是否成功
        self.fail_streak = 0          # 连续失败计数（退避用）

    @property
    def ch(self):
        return (self.master - 1) * 8 + self.addr


class OpmBus:
    """一个主站的串口事务与轮询。所有串口事务持锁，线程安全。"""

    def __init__(self, master, port, baud=115200, transport=None, log=print,
                 timeout=0.3, retries=2):
        self.master = master
        self.port = port
        self.log = log
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("通信超时必须是有限正数")
        if not isinstance(retries, int) or retries < 0:
            raise ValueError("重试次数必须是非负整数")
        self.retries = retries
        self.channels = [OpmChannel(master, a) for a in range(1, 9)]
        self.lock = threading.Lock()
        self._closed = threading.Event()
        self._timeout = timeout
        self._poll_count = 0
        if transport is None:
            import serial
            transport = serial.Serial(port, baud, bytesize=8, parity="N",
                                      stopbits=1, timeout=min(timeout, 0.05),
                                      write_timeout=timeout)
        self.ser = transport

    # ---------- Modbus 事务 ----------
    def _read_response(self, req, resp_len, deadline):
        """限时拼接短读，校验完整帧后才接受数据或异常响应。"""
        slave, fc = req[:2]
        buf = bytearray()
        while not self._closed.is_set() and time.monotonic() < deadline:
            chunk = self.ser.read(1)
            if not chunk:
                time.sleep(0.002)
                continue
            buf += chunk
            # Modbus RTU ADU 最长 256 字节；噪声不应无限占用内存。
            if len(buf) > 256:
                del buf[:-256]
            for i in range(len(buf) - 1):
                if buf[i] != slave:
                    continue
                response_fc = buf[i + 1]
                if response_fc == fc | 0x80:
                    length = 5
                elif response_fc == fc:
                    length = resp_len
                    if fc in (0x03, 0x04):
                        if len(buf) - i < 3 or buf[i + 2] != resp_len - 5:
                            continue
                else:
                    continue
                if len(buf) - i < length:
                    continue
                frame = bytes(buf[i:i + length])
                if crc16(frame[:-2]) != frame[-2:]:
                    continue
                if response_fc == fc and fc == 0x06 and frame != req:
                    continue
                return frame
        return None

    def _transaction(self, slave, fc, payload, resp_len, attempts=None):
        attempts = self.retries if attempts is None else attempts
        if not isinstance(slave, int) or not 1 <= slave <= 247:
            raise ValueError("从站地址必须是 1~247 的整数")
        if not isinstance(attempts, int) or attempts < 0:
            raise ValueError("重试次数必须是非负整数")
        req = bytes([slave, fc]) + payload
        req += crc16(req)
        with self.lock:
            for _ in range(attempts + 1):
                if self._closed.is_set():
                    return None
                try:
                    self.ser.reset_input_buffer()
                    if self.ser.write(req) != len(req):
                        raise OSError("串口未完整发送请求")
                    resp = self._read_response(req, resp_len,
                                               time.monotonic() + self._timeout)
                except Exception as e:
                    self.log("ERROR", f"[功率计] 主站{self.master}({self.port}) 收发异常: {e}")
                    continue
                if resp is None or self._closed.is_set():
                    continue
                if resp[1] == fc | 0x80:
                    self.log("WARNING", f"[功率计] 从站{slave} Modbus 异常码 0x{resp[2]:02X}")
                    return None
                return resp
        return None

    def read_regs(self, slave, fc, start, count, attempts=None):
        """读寄存器，返回 list[uint16]；失败返回 None"""
        if fc not in (0x03, 0x04):
            raise ValueError("读取寄存器只支持功能码 0x03/0x04")
        if (not isinstance(start, int) or not isinstance(count, int)
                or not 0 <= start <= 0xFFFF or not 1 <= count <= 125
                or start + count > 0x10000):
            raise ValueError("寄存器范围或数量无效")
        resp = self._transaction(slave, fc, struct.pack(">HH", start, count),
                                 5 + 2 * count, attempts=attempts)
        if resp is None:
            return None
        return [int.from_bytes(resp[3 + i * 2:5 + i * 2], "big") for i in range(count)]

    # ---------- 对外接口 ----------
    def probe(self, addr):
        """探测单台：一次读 0x00 起 30 个寄存器（含 DEV_TYPE/名称/SN），
        成功返回 SN 字符串，失败返回 None"""
        regs = self.read_regs(addr, 0x03, 0x00, 30, attempts=1)
        if not regs or regs[REG_DEV_TYPE] != 0x0001:
            return None
        raw = b"".join(r.to_bytes(2, "big") for r in regs[REG_DEV_SN:REG_DEV_SN + 8])
        try:
            # 固件可能用空格或 NUL 补齐固定宽度字符串。
            sn = raw.split(b"\0", 1)[0].decode("ascii").strip()
        except UnicodeDecodeError:
            return None
        return sn if sn and all(32 <= ord(c) < 127 for c in sn) else None

    def read_power(self, addr):
        """读光功率，返回 mW（float）；失败返回 None"""
        regs = self.read_regs(addr, 0x04, REG_POWER, 2)
        if not regs:
            return None
        val = (regs[0] << 16) | regs[1]
        if val >= 0x80000000:
            val -= 0x100000000
        return val / 1e6

    def set_wavelength(self, addr, nm):
        """设置波长（寄存器 0x28，掉电保存），返回是否成功"""
        if (not isinstance(nm, (int, float)) or not math.isfinite(nm)
                or int(nm) != nm or not 1 <= nm <= 0xFFFF):
            raise ValueError("波长必须是 1~65535 的整数 nm")
        resp = self._transaction(addr, 0x06, struct.pack(">HH", REG_WAVELENGTH, int(nm)), 8)
        return resp is not None

    def scan(self):
        """扫描本主站地址 1~8，返回 {addr: sn}（只含应答的）"""
        found = {}
        for addr in range(1, 9):
            sn = self.probe(addr)
            if sn:
                found[addr] = sn
        return found

    def poll_once(self):
        """轮询本主站通道（enabled 的才读），更新通道状态。
        连续失败 ≥3 次的通道退避为每 5 轮重试 1 次。
        返回 [(OpmChannel, power_mw 或 None)]"""
        results = []
        for ch in self.channels:
            if not ch.enabled:
                ch.online = False
                ch.power_mw = None
                ch.fail_streak = 0
                results.append((ch, None))
                continue
            if ch.fail_streak >= 3 and self._poll_count % 5 != 0:
                results.append((ch, None))
                continue
            power = self.read_power(ch.addr)
            ch.power_mw = power
            ch.online = power is not None
            ch.fail_streak = 0 if power is not None else ch.fail_streak + 1
            results.append((ch, power))
        self._poll_count += 1
        return results

    def close(self):
        self._closed.set()
        with self.lock:
            try:
                self.ser.close()
            except Exception:
                pass
