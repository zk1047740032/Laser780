# -*- coding: utf-8 -*-
"""把从站地址改成与 SN 对应:001→1, 002→2, ...(功能码 0x06 写寄存器 0x02,掉电保存)

安全措施:
- 写之前先读 SN 核对身份,对不上就跳过,绝不盲写
- 写之后在新地址读回验证 SN,并确认旧地址已无应答
- MAP 仅填写实际需要改址的设备；新地址已被占用时跳过
"""
import sys

import serial

PORT = 'COM31'
BAUD = 115200

# (当前地址, 新地址, 期望SN)
# 2026-09-20 已完成:001~007 → 地址1~7,008 也已上线补改。
# 以后新增待改设备往这里加一行重跑即可,已改过的行删掉或注释掉。
MAP = [
    (20, 8, 'ED02269008_PZ'),
]


def crc16(data: bytes) -> bytes:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return bytes([crc & 0xFF, crc >> 8])


def read_regs(ser, addr, start, count, timeout=0.3):
    req = bytes([addr, 0x03, start >> 8, start & 0xFF, count >> 8, count & 0xFF])
    req += crc16(req)
    ser.timeout = timeout
    ser.reset_input_buffer()
    ser.write(req)
    resp = ser.read(5 + 2 * count)
    if (len(resp) == 5 + 2 * count and resp[:2] == bytes([addr, 0x03])
            and resp[2] == 2 * count and crc16(resp[:-2]) == resp[-2:]):
        n = resp[2]
        return [int.from_bytes(resp[3 + i * 2: 5 + i * 2], 'big')
                for i in range(n // 2)]
    return None


def regs_to_str(regs):
    return ''.join(chr(r >> 8) + chr(r & 0xFF) for r in regs).strip(' \x00\t\r\n')


def read_sn(ser, addr):
    regs = read_regs(ser, addr, 0x0016, 8)
    return regs_to_str(regs) if regs else None


def write_addr(ser, old, new):
    """0x06 写 SLAVE_ADDR(0x02)。按协议,响应用新地址回显。"""
    if not (1 <= old <= 247 and 1 <= new <= 247) or old == new:
        raise ValueError("新旧从站地址必须是 1~247 范围内的不同地址")
    req = bytes([old, 0x06, 0x00, 0x02, new >> 8, new & 0xFF])
    req += crc16(req)
    ser.timeout = 0.5
    ser.reset_input_buffer()
    ser.write(req)
    resp = ser.read(8)
    expect = bytes([new, 0x06, 0x00, 0x02, new >> 8, new & 0xFF]) + crc16(
        bytes([new, 0x06, 0x00, 0x02, new >> 8, new & 0xFF]))
    return resp == expect



def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with serial.Serial(PORT, BAUD, bytesize=8, parity='N', stopbits=1, timeout=0.3) as ser:
        print(f"改址开始:{PORT} @ {BAUD} 8N1")
        print("规则:SN 尾号 00X → 地址 X\n")

        results = []
        for old, new, want_sn in MAP:
            print(f"── 地址 {old:>2} → {new}:期望 {want_sn}")
            sn = read_sn(ser, old)
            if sn != want_sn:
                print(f"  ✗ 身份不符或无应答(读到:{sn}),跳过,不动它")
                results.append((old, new, want_sn, 'SKIP'))
                continue
            if read_regs(ser, new, 0x0000, 2) is not None:
                print(f"  ✗ 新地址 {new} 已被占用，跳过，避免地址冲突")
                results.append((old, new, want_sn, "SKIP"))
                continue
            print(f"  当前 SN = {sn} ✓,执行写地址 ...")
            if write_addr(ser, old, new):
                print(f"  写入成功(新地址回显正确)")
            else:
                print(f"  写入响应异常,用新地址直接验证")

            sn2 = read_sn(ser, new)
            gone = read_regs(ser, old, 0x0000, 2) is None
            if sn2 == want_sn and gone:
                print(f"  ✓ 验证通过:新地址 {new} 读到 {sn2},旧地址 {old} 已无应答")
                results.append((old, new, want_sn, 'OK'))
            else:
                print(f"  ✗ 验证失败:新地址读到 {sn2},旧地址消失={gone}")
                results.append((old, new, want_sn, 'FAIL'))


        print("\n===== 汇总 =====")
        ok = sum(1 for *_, r in results if r == 'OK')
        for old, new, sn, r in results:
            print(f"  {sn}  {old:>2} → {new:<2}  {r}")
        print(f"\n成功 {ok}/{len(MAP)}。")


if __name__ == "__main__":
    main()
