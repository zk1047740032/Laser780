# -*- coding: utf-8 -*-
"""光功率计 Modbus-RTU 通信测试(只读,不写任何寄存器)

用法:
    python 功率计通信测试.py            # 默认 COM31,从站 1~8 各测一遍
    python 功率计通信测试.py COM5 2     # 指定串口和从站地址
"""
import sys
import time

import serial

BAUD = 115200        # 默认波特率


def crc16(data: bytes) -> bytes:
    """Modbus CRC16,低字节在前"""
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return bytes([crc & 0xFF, crc >> 8])


class OPM:
    def __init__(self, port, slave, baud=BAUD):
        self.ser = serial.Serial(port, baud, bytesize=8, parity='N',
                                 stopbits=1, timeout=0.5)
        self.slave = slave

    def read_regs(self, fc, start, count):
        """读寄存器,返回 list[uint16];异常/无响应返回 None 并打印原因"""
        req = bytes([self.slave, fc, start >> 8, start & 0xFF,
                     count >> 8, count & 0xFF])
        req += crc16(req)
        self.ser.reset_input_buffer()
        self.ser.write(req)
        resp = self.ser.read(5 + 2 * count)
        print(f"  TX {req.hex(' ')}")
        print(f"  RX {resp.hex(' ') if resp else '(无响应)'}")
        if len(resp) < 5:
            print("  ✗ 无响应/超时")
            return None
        if resp[1] & 0x80:
            print(f"  ✗ Modbus 异常码: 0x{resp[2]:02X}")
            return None
        if resp[:2] != bytes([self.slave, fc]) or crc16(resp[:-2]) != resp[-2:]:
            print("  ✗ 校验或帧头不符")
            return None
        if len(resp) != 5 + 2 * count or resp[2] != 2 * count:
            print("  ✗ 响应长度或寄存器数量不符")
            return None
        n = resp[2]
        return [int.from_bytes(resp[3 + i * 2: 5 + i * 2], 'big')
                for i in range(n // 2)]

    def regs_to_str(self, regs):
        return ''.join(chr(r >> 8) + chr(r & 0xFF) for r in regs).strip(' \x00\t\r\n')


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    PORT = sys.argv[1] if len(sys.argv) > 1 else 'COM31'
    SLAVES = [int(sys.argv[2])] if len(sys.argv) > 2 else list(range(1, 9))  # SN 00X ↔ 地址 X
    for slave in SLAVES:
        print(f"\n{'=' * 50}")
        print(f"打开 {PORT} @ {BAUD} 8N1,从站地址 {slave}")
        print('=' * 50)
        m = OPM(PORT, slave)

        try:
            print("\n== 1. 读设备类型 / 固件版本 (0x03, 0x00, 2) ==")
            regs = m.read_regs(0x03, 0x00, 2)
            if regs:
                print(f"  DEV_TYPE   = 0x{regs[0]:04X} (协议规定 0x0001)")
                print(f"  FW_VERSION = 0x{regs[1]:04X}")

            print("\n== 2. 读设备名称 / 序列号 / 校准日期 (0x03) ==")
            name = m.read_regs(0x03, 0x06, 16)
            sn = m.read_regs(0x03, 0x16, 8)
            cal = m.read_regs(0x03, 0x1E, 8)
            if name:
                print(f"  DEV_NAME  = '{m.regs_to_str(name)}'")
            if sn:
                print(f"  DEV_SN    = '{m.regs_to_str(sn)}'")
            if cal:
                print(f"  CAL_DATE  = '{m.regs_to_str(cal)}'")

            print("\n== 3. 读波长范围 / 当前波长 (0x03, 0x26, 3) ==")
            regs = m.read_regs(0x03, 0x26, 3)
            if regs:
                print(f"  WL_START={regs[0]}nm  WL_STOP={regs[1]}nm  "
                      f"WAVELENGTH={regs[2]}nm")

            print("\n== 4. 读光功率 (0x04, 0x29, 2 → INT32 nW) ==")
            print("  按寄存器表地址 0x29 尝试:")
            regs = m.read_regs(0x04, 0x29, 2)
            if regs is None:
                print("  协议示例里用的是 0x2B,换地址再试:")
                regs = m.read_regs(0x04, 0x2B, 2)
            if regs is None:
                print("  再换功能码 0x03 读 0x29:")
                regs = m.read_regs(0x03, 0x29, 2)
            if regs:
                val = (regs[0] << 16) | regs[1]
                if val >= 0x80000000:
                    val -= 0x100000000
                print(f"  ★ 光功率 = {val} nW = {val / 1e6} mW")

            if regs:
                print(f"\n== 5. 连续读功率 10 次(每 0.5s) ==")
                for _ in range(10):
                    r = m.read_regs(0x04, 0x29, 2) or m.read_regs(0x04, 0x2B, 2)
                    if r:
                        v = (r[0] << 16) | r[1]
                        if v >= 0x80000000:
                            v -= 0x100000000
                        print(f"  {time.strftime('%H:%M:%S')}  {v} nW")
                    time.sleep(0.5)

        finally:
            m.ser.close()
    print("\n完成。")


if __name__ == '__main__':
    main()
