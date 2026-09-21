# -*- coding: utf-8 -*-
"""功率计点名:轮询地址 1~8,读 SN / 名称 / 光功率(mW),校验 SN 尾号 = 地址。

用法:
    python 功率计扫描.py          # 点名 1~8,秒出
    python 功率计扫描.py full     # 全扫 1~100(查计划外地址用;空地址多,慢 ~20s)
"""
import sys

import serial

PORT = 'COM31'
BAUD = 115200


def crc16(data: bytes) -> bytes:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return bytes([crc & 0xFF, crc >> 8])


def read_regs(ser, addr, start, count, timeout=0.2, fc=0x03):
    req = bytes([addr, fc, start >> 8, start & 0xFF, count >> 8, count & 0xFF])
    req += crc16(req)
    ser.timeout = timeout
    ser.reset_input_buffer()
    ser.write(req)
    resp = ser.read(5 + 2 * count)
    if (len(resp) == 5 + 2 * count and resp[:2] == bytes([addr, fc])
            and resp[2] == 2 * count and crc16(resp[:-2]) == resp[-2:]):
        n = resp[2]
        return [int.from_bytes(resp[3 + i * 2: 5 + i * 2], 'big')
                for i in range(n // 2)]
    return None


def read_power_nw(ser, addr):
    """读光功率(0x04 @ 0x29,INT32),返回 nW 或 None"""
    regs = read_regs(ser, addr, 0x29, 2, fc=0x04)
    if not regs:
        return None
    val = (regs[0] << 16) | regs[1]
    return val - 0x100000000 if val >= 0x80000000 else val


def fmt_mw(nw):
    mw = nw / 1e6
    if abs(mw) >= 100:
        return f"{mw:.2f}"
    if abs(mw) >= 1:
        return f"{mw:.4f}"
    return f"{mw:.6f}"


def regs_to_str(regs):
    return ''.join(chr(r >> 8) + chr(r & 0xFF) for r in regs).strip(' \x00\t\r\n')



def main():
    FULL = len(sys.argv) > 1 and sys.argv[1].lower() in ('full', '全')
    ADDRS = range(1, 101) if FULL else range(1, 9)   # 规则:SN 尾号 00X ↔ 地址 X
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with serial.Serial(PORT, BAUD, bytesize=8, parity='N', stopbits=1, timeout=0.2) as ser:
        print(f"扫描 {PORT} @ {BAUD} 8N1,地址范围 "
              f"{'1~100(全扫)' if FULL else '1~8(点名)'} ...\n")

        found = {}
        for addr in ADDRS:
            if read_regs(ser, addr, 0x0000, 2):   # 探测:读 DEV_TYPE+FW
                info = read_regs(ser, addr, 0x0006, 16)   # DEV_NAME
                sn = read_regs(ser, addr, 0x0016, 8)      # DEV_SN
                nw = read_power_nw(ser, addr)             # 光功率
                found[addr] = (
                    regs_to_str(info) if info else '?',
                    regs_to_str(sn) if sn else '?',
                    nw,
                )
                pw = f"{fmt_mw(nw)} mW" if nw is not None else "读取失败"
                print(f"  地址 {addr:>3}: SN={found[addr][1]}  型号={found[addr][0]}  "
                      f"功率={pw}")


        print(f"\n共发现 {len(found)} 台设备。")
        expected = list(range(1, 9))          # 规则:SN 尾号 00X ↔ 地址 X(2026-09-20 改址后)
        missing = [a for a in expected if a not in found]
        extra = [a for a in found if a not in expected]
        if missing:
            print(f"✗ 缺少地址: {missing}")
        if extra:
            print(f"! 计划外地址: {extra}")
        if not missing and not extra:
            print(f"✓ 地址正好是 1~8 共 {len(expected)} 台")

        mismatch = [a for a in found
                    if found[a][1] != f'ED02269{a:03d}_PZ']
        if mismatch:
            print(f"✗ 地址与 SN 不对应的: {[(a, found[a][1]) for a in mismatch]}")
        elif not extra:
            print("✓ 每台 SN 尾号 = 地址,一一对应")

        print("\n汇总(地址 | SN | 光功率 mW):")
        for a in sorted(found):
            name, sn, nw = found[a]
            pw = f"{fmt_mw(nw)}" if nw is not None else "读取失败"
            print(f"  {a:>2}  |  {sn}  |  {pw}")


if __name__ == "__main__":
    main()
