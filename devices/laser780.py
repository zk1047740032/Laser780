"""780 激光器串口通信层（v2）

帧格式（docs/780通讯协议.md）：
    0x50 + M_ADD + S_ADD + CMD + LEN + DATA... + CRC0(累加和) + CRC1(异或) + 0x0D 0x0A
    校验范围：M_ADD 到 DATA（不含头字节、CRC 和结尾）
字段偏移参照 780串口通信.py（实机验证过，电流2 的字节交错是协议现状，勿"修正"）。
"""

import math
import struct
import threading
import time

HEAD = 0x50
M_ADD = 0x00
S_ADD = 0x64
TAIL = b"\x0d\x0a"
TEMPERATURE_SCALE = 1000.0  # 协议温度为毫摄氏度；实机原始值 41013 表示 41.013 ℃

# 指令 → 回复命令字
_REPLY_CMD = {0xA9: 0xB7, 0xA8: 0xB8}
_REPLY_LEN = {0xB7: 40, 0xB8: 1}


class Laser780:
    """单台激光器。transport 可注入 mock 串口对象做无硬件联调。"""

    def __init__(self, port, baudrate=115200, transport=None, log=print,
                 timeout=0.5, retries=2):
        self.port = port
        self.log = log
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("通信超时必须是有限正数")
        if not isinstance(retries, int) or retries < 0:
            raise ValueError("重试次数必须是非负整数")
        self.retries = retries
        self._timeout = timeout
        self.lock = threading.Lock()
        self._closed = threading.Event()
        if transport is None:
            import serial
            transport = serial.Serial(port, baudrate, timeout=min(timeout, 0.05),
                                      write_timeout=timeout)
        self.ser = transport

    # ---------- 帧构造 / 校验 ----------
    @staticmethod
    def _crc(data: bytes) -> bytes:
        crc0 = sum(data) & 0xFF
        crc1 = 0
        for b in data:
            crc1 ^= b
        return bytes([crc0, crc1])

    def _build(self, cmd: int, data: bytes = b"") -> bytes:
        frame = bytearray([HEAD, M_ADD, S_ADD, cmd, len(data)])
        frame += data
        frame += self._crc(bytes(frame[1:]))
        frame += TAIL
        return bytes(frame)

    def _read_frame(self, deadline: float, expect=None):
        """拼接分段回复，忽略脏数据和非本次应答，单调时钟超时返回 None。"""
        buf = bytearray()
        while not self._closed.is_set() and time.monotonic() < deadline:
            b = self.ser.read(1)
            if not b:
                time.sleep(0.002)
                continue
            buf += b
            # 最大帧为 5 + 255 + 4 字节，噪声不能导致无限累积。
            if len(buf) > 264:
                del buf[:-264]
            for i in range(len(buf)):
                if buf[i] != HEAD or len(buf) - i < 5:
                    continue
                if buf[i + 1:i + 3] != bytes([M_ADD, S_ADD]):
                    continue
                if expect is not None and buf[i + 3] != expect:
                    continue
                expected_len = _REPLY_LEN.get(buf[i + 3])
                if expected_len is not None and buf[i + 4] != expected_len:
                    continue
                total = 5 + buf[i + 4] + 4
                if len(buf) - i < total:
                    continue
                frame = bytes(buf[i:i + total])
                if frame[-2:] != TAIL:
                    continue
                if self._crc(frame[1:-4]) != frame[-4:-2]:
                    continue
                return frame
        return None

    def _transaction(self, cmd: int, data: bytes = b""):
        """发送并等回复，失败重试；成功返回 DATA 段，失败返回 None"""
        req = self._build(cmd, data)
        expect = _REPLY_CMD.get(cmd)
        with self.lock:
            for _ in range(self.retries + 1):
                if self._closed.is_set():
                    return None
                try:
                    if hasattr(self.ser, "reset_input_buffer"):
                        self.ser.reset_input_buffer()
                    if self.ser.write(req) != len(req):
                        raise OSError("串口未完整发送请求")
                    frame = self._read_frame(time.monotonic() + self._timeout, expect)
                except Exception as e:
                    self.log("ERROR", f"[激光器] {self.port} 收发异常: {e}")
                    continue
                if frame is not None and not self._closed.is_set():
                    n = frame[4]
                    reply = frame[5:5 + n]
                    # CurrentOnEN 必须与关断请求一致，收到 B8 不代表已关闭。
                    if cmd == 0xA8 and reply != data[:1]:
                        self.log("WARNING", "[激光器] 使能状态未按请求改变")
                        continue
                    return reply
        return None

    # ---------- 对外接口 ----------
    def query(self):
        """0xA9 查询参数，成功返回 dict，失败返回 None"""
        d = self._transaction(0xA9)
        if d is None:
            return None
        if len(d) != 40:
            self.log("WARNING", f"[激光器] 0xA9 数据长度异常: {len(d)}")
            return None

        u16 = lambda a, b: struct.unpack(">H", d[a:b])[0]
        return {
            # 设置值
            "temp_diode_set": u16(0, 2) / TEMPERATURE_SCALE,
            "temp_grating_set": u16(2, 4) / TEMPERATURE_SCALE,
            "current_set": u16(4, 6),
            "current_backup_set": u16(6, 8),
            "power_set": u16(8, 10),
            "hv": d[10], "ps_on": d[11], "nr_on": d[12], "current_on": d[13],
            # 实际值（current_backup_act 取 d14 与 d17，字节交错为协议现状）
            "current_backup_act": struct.unpack(">H", bytes([d[14], d[17]]))[0],
            "temp_diode_act": u16(15, 17) / TEMPERATURE_SCALE,
            "temp_grating_act": u16(18, 20) / TEMPERATURE_SCALE,
            "temp_grating_flag": d[20],
            "temp_case": u16(21, 23) / TEMPERATURE_SCALE,
            "current_act": u16(23, 25),
            "current_flag": d[25],
            "hours": (d[26] << 16) | (d[27] << 8) | d[28],
            "minutes": d[29],
            "pd1": (d[31] << 16) | (d[32] << 8) | d[33],
            "pd2": u16(34, 36),
            "power_pd": u16(36, 38),
            "untidrift_mode": d[38],
            "tempfeedback_mode": d[39],
        }

    def probe(self):
        """自检：能否读到参数"""
        return self.query()

    def laser_off(self):
        """关断激光器：0xA8 CurrentOnEN=0、SAVE_FLAG=0（运行态关闭，不写 Flash）。
        与旧版 On/Off 按钮的等价性需实机确认。"""
        return self._transaction(0xA8, bytes([0x00, 0x00])) == b"\x00"

    def close(self):
        self._closed.set()
        with self.lock:
            try:
                self.ser.close()
            except Exception:
                pass
