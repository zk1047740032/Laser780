"""无硬件联调用的模拟串口层

MockSerial 兼容 pyserial 常用接口（write/read/reset_input_buffer/close），
收到请求后同步生成回复。MockLaserSerial 模拟激光器，MockOpmSerial 模拟
一个主站（8 台功率计）。通过实例属性控制故障场景：

    MockOpmSerial: offline_addrs（不应答的地址集合）、power_mw（{addr: mW}，
                   未指定的地址默认 2.0mW 并带微小抖动）
    MockLaserSerial: offline（整体掉线）、sent_off（测试断言：是否收到关断）
"""

import random
import struct

from .laser780 import HEAD, M_ADD, S_ADD, TAIL, Laser780
from .opm import REG_POWER, REG_WAVELENGTH, crc16


class MockSerial:
    offline = False

    def __init__(self, *args, **kwargs):
        self._rx = bytearray()
        self.is_open = True

    def write(self, data):
        if not self.is_open:
            raise OSError("模拟串口已关闭")
        if not self.offline:
            resp = self._handle(bytes(data))
            if resp:
                self._rx.extend(resp)
        return len(data)

    def read(self, n=1):
        if not self.is_open:
            raise OSError("模拟串口已关闭")
        out = bytes(self._rx[:n])
        del self._rx[:n]
        return out

    def reset_input_buffer(self):
        self._rx.clear()

    def close(self):
        self.is_open = False
        self._rx.clear()

    def _handle(self, request):
        raise NotImplementedError


class MockLaserSerial(MockSerial):
    """模拟激光器：0xA9 回固定参数，0xA8 记录开关状态"""

    def __init__(self):
        super().__init__()
        self.current_on = True
        self.sent_off = False
        self.cmd_count = {"A9": 0, "A8": 0}

    def _handle(self, req):
        if (len(req) < 9 or req[0] != HEAD or req[-2:] != TAIL
                or req[1:3] != bytes([M_ADD, S_ADD])
                or len(req) != 9 + req[4]):
            return None
        if Laser780._crc(req[1:-4]) != req[-4:-2]:
            return None
        cmd, ln = req[3], req[4]
        data = req[5:5 + ln]
        if cmd == 0xA9 and ln == 0:
            self.cmd_count["A9"] += 1
            return self._frame(0xB7, self._build_params())
        if cmd == 0xA8 and ln == 2 and data[0] in (0, 1):
            self.cmd_count["A8"] += 1
            self.current_on = bool(data[0])
            if not data[0]:
                self.sent_off = True
            return self._frame(0xB8, bytes([1 if self.current_on else 0]))
        return None

    @staticmethod
    def _frame(cmd, data):
        f = bytearray([HEAD, M_ADD, S_ADD, cmd, len(data)]) + data
        f += Laser780._crc(bytes(f[1:]))
        return bytes(f) + TAIL

    def _build_params(self):
        d = bytearray(40)
        struct.pack_into(">H", d, 0, 25000)   # temp_diode_set，毫摄氏度
        struct.pack_into(">H", d, 2, 30000)   # temp_grating_set，毫摄氏度
        struct.pack_into(">H", d, 4, 800)     # current_set
        struct.pack_into(">H", d, 6, 400)     # current_backup_set
        struct.pack_into(">H", d, 8, 100)     # power_set
        d[10], d[11], d[12] = 1, 1, 0
        d[13] = 1 if self.current_on else 0
        d[14] = 0x01                         # current_backup_act MSB（d17 是 LSB）
        struct.pack_into(">H", d, 15, 25120)  # temp_diode_act，25.120 ℃
        d[17] = 0x91                           # current_backup_act LSB → 401
        struct.pack_into(">H", d, 18, 30050)  # temp_grating_act，30.050 ℃
        d[20] = 0
        struct.pack_into(">H", d, 21, 3100)   # temp_case，3.100 ℃
        struct.pack_into(">H", d, 23, 802)    # current_act
        d[25] = 0
        d[26], d[27], d[28] = 0, 1, 123       # hours
        d[29] = 45                            # minutes
        struct.pack_into(">BBB", d, 31, 0x01, 0x38, 0xE8)   # pd1
        struct.pack_into(">H", d, 34, 3000)   # pd2
        struct.pack_into(">H", d, 36, 1500)   # power_pd
        return bytes(d)


class MockOpmSerial(MockSerial):
    """模拟一个主站的 8 台功率计（Modbus-RTU 从站 1~8）"""

    def __init__(self):
        super().__init__()
        self.offline_addrs = set()
        self.power_mw = {}
        self.wavelengths = {}
        self.read_counts = {}   # addr → 收到的请求次数（测试断言用）

    def _handle(self, req):
        if len(req) < 4 or crc16(req[:-2]) != req[-2:]:
            return None
        addr, fc = req[0], req[1]
        if addr in self.offline_addrs or not 1 <= addr <= 8:
            return None
        self.read_counts[addr] = self.read_counts.get(addr, 0) + 1
        if fc in (0x03, 0x04):
            if len(req) != 8:
                return None
            start, count = struct.unpack(">HH", req[2:6])
            if not 1 <= count <= 125:
                return self._exception(addr, fc, 0x03)
            # V1.2 实测注记：0x2B/0x2C 为读零的保留地址，0x2D 起报错。
            if start + count > 0x2D:
                return self._exception(addr, fc, 0x02)
            regs = self._regs(addr, fc, start, count)
            data = b"".join(struct.pack(">H", r) for r in regs)
            head = bytes([addr, fc, len(data)])
            return head + data + crc16(head + data)
        if fc == 0x06:
            if len(req) != 8:
                return None
            reg, val = struct.unpack(">HH", req[2:6])
            if reg == REG_WAVELENGTH:
                if not 350 <= val <= 1100:
                    return self._exception(addr, fc, 0x03)
                self.wavelengths[addr] = val
            else:
                return self._exception(addr, fc, 0x02)
            return req   # 原样回显
        return self._exception(addr, fc, 0x01)

    @staticmethod
    def _exception(addr, fc, code):
        data = bytes([addr, fc | 0x80, code])
        return data + crc16(data)

    def _regs(self, addr, fc, start, count):
        regs = [0] * count
        for i in range(count):
            r = start + i
            if r == 0x00:
                regs[i] = 0x0001                       # DEV_TYPE
            elif r == 0x01:
                regs[i] = 0x0100                       # FW_VERSION
            elif 0x06 <= r <= 0x15:
                name = "PMS500M-CH8".ljust(32)
                regs[i] = (ord(name[(r - 0x06) * 2]) << 8) | ord(name[(r - 0x06) * 2 + 1])
            elif 0x16 <= r <= 0x1D:
                sn = f"ED02269{addr:03d}_PZ".ljust(16)
                regs[i] = (ord(sn[(r - 0x16) * 2]) << 8) | ord(sn[(r - 0x16) * 2 + 1])
            elif r == 0x26:
                regs[i] = 350                           # WL_START
            elif r == 0x27:
                regs[i] = 1100                          # WL_STOP
            elif r == REG_WAVELENGTH:
                regs[i] = self.wavelengths.get(addr, 780)
        if fc == 0x04 and start == REG_POWER and count == 2:
            mw = self.power_mw.get(addr)
            if mw is None:
                mw = 2.0 * (1 + random.uniform(-0.002, 0.002))
            v = int(mw * 1e6) & 0xFFFFFFFF
            regs = [v >> 16, v & 0xFFFF]
        return regs
