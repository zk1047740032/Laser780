# -*- coding: utf-8 -*-
"""功率计无响应诊断：被动监听、扫描合法从站地址、尝试波特率及校验位；只读寄存器。"""
import sys
import time

import serial

PORT = 'COM31'


def crc16(data: bytes) -> bytes:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return bytes([crc & 0xFF, crc >> 8])


def try_read(ser, addr, fc=0x03, start=0x0000, count=2, timeout=0.3):
    req = bytes([addr, fc, start >> 8, start & 0xFF, count >> 8, count & 0xFF])
    req += crc16(req)
    ser.timeout = timeout
    ser.reset_input_buffer()
    ser.write(req)
    resp = ser.read(5 + 2 * count)
    if len(resp) < 5 or resp[0] != addr or crc16(resp[:-2]) != resp[-2:]:
        return None
    if resp[1] == (fc | 0x80) and len(resp) == 5:
        return resp
    if resp[1] == fc and len(resp) == 5 + 2 * count and resp[2] == 2 * count:
        return resp
    return None



def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with serial.Serial(PORT, 115200, bytesize=8, parity='N', stopbits=1, timeout=1) as ser:

        print("[1] Passive listen 3s (device speaks on its own?)")
        ser.timeout = 3
        data = ser.read(512)
        print("    received:", data.hex(' ') if data else "(nothing)")
        if data:
            print("    *** Device transmits spontaneously — IT is the master. ***")

        print("\n[2] Slave address scan 1..247 @ 115200 8N1")
        hits = []
        for addr in range(1, 248):
            resp = try_read(ser, addr)
            if resp:
                print(f"    *** addr {addr} responded: {resp.hex(' ')}")
                hits.append(addr)
        if not hits:
            print("    no response from any address 1..247")

        print("\n[3] Baud scan @ addr 1 (fc 0x03 & 0x04)")
        for baud in (9600, 19200, 38400, 57600, 115200):
            ser.baudrate = baud
            for fc in (0x03, 0x04):
                resp = try_read(ser, 1, fc=fc)
                if resp:
                    print(f"    *** {baud}bps fc 0x{fc:02X} responded: {resp.hex(' ')}")
            # also try common parity variants quickly at this baud
            for par in ('E', 'O'):
                ser.parity = par
                resp = try_read(ser, 1)
                if resp:
                    print(f"    *** {baud}bps parity {par} responded: {resp.hex(' ')}")
            ser.parity = 'N'
        print("    baud scan done")



if __name__ == "__main__":
    main()
