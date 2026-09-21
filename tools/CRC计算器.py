# -*- coding: utf-8 -*-
"""Modbus CRC 计算器:输入指令前半段,补上 CRC 输出完整指令

用法:
    python CRC计算器.py                    # 交互模式,连续输入,q 退出
    python CRC计算器.py 0A 04 00 29 00 02  # 一次性计算

输入格式随意,以下写法都可以:
    0A 04 00 29 00 02
    0a0400290002
    0x0A,0x04,0x00,0x29,0x00,0x02
"""
import sys

# 输入时随便用的分隔符(含中文全角空格/逗号,防止输入法状态带来的问题)
SEPARATORS = ' \t,，、:：;；-_\u3000'
FUNC_CODES = {0x03: '读保持寄存器', 0x04: '读输入寄存器',
              0x06: '写单个寄存器', 0x10: '写多个寄存器'}


def crc16(data: bytes) -> bytes:
    """Modbus CRC16,返回低字节在前"""
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return bytes([crc & 0xFF, crc >> 8])


def parse_bytes(text: str):
    """把用户输入解析成字节;失败返回 None 并打印原因"""
    for sep in SEPARATORS:
        text = text.replace(sep, ' ')
    tokens = [t for t in text.split() if t]
    if not tokens:
        print('  ✗ 没有内容,请输入十六进制字节')
        return None

    out = bytearray()
    for tok in tokens:
        t = tok[2:] if tok[:2].lower() == '0x' else tok   # 去掉 0x 前缀
        if not t or not all(c in '0123456789abcdefABCDEF' for c in t):
            print(f'  ✗ "{tok}" 不是合法的十六进制')
            return None
        if len(t) > 2 and len(t) % 2:
            print(f'  ✗ "{tok}" 位数是奇数,检查是不是少打/多打了字符')
            return None
        if len(t) == 1:
            t = '0' + t                                   # 单个 "a" 视作 0x0A
        for i in range(0, len(t), 2):
            out.append(int(t[i:i + 2], 16))
    return bytes(out)


def show(frame_part: bytes):
    if len(frame_part) < 2:
        print('  ✗ 指令至少需要从站地址和功能码两个字节')
        return
    frame = frame_part + crc16(frame_part)
    crc_str = frame[-2:].hex(' ').upper()
    print(f'  CRC      : {crc_str}  (低字节在前)')
    print(f'  完整指令 : {frame.hex(" ").upper()}')
    print(f'  紧凑格式 : {frame.hex().upper()}')

    addr, fc = frame[0], frame[1]

    # 防呆:是不是把旧 CRC 一起输入了?
    if fc in (0x03, 0x04, 0x06) and len(frame_part) != 6:
        print(f'  ⚠ 功能码 {fc:02X} 的请求前半段固定 6 字节,你输入了 {len(frame_part)} 字节'
              ' — 是不是把旧 CRC 或多余字节也带进来了?')
    if len(frame_part) >= 8 and crc16(frame_part[:-2]) == frame_part[-2:]:
        print('  ⚠ 你输入的末尾 2 字节本身就是正确的 CRC,这条指令已经完整,直接发即可!')

    # 顺手做两个基础检查,帮着拦住手滑
    if addr == 0:
        print('  ⚠ 地址 00 是广播地址,从站只执行不应答,慎用')
    elif addr > 247:
        print(f'  ⚠ 从站地址 {addr} 超出 Modbus 合法范围 1~247')
    if fc in FUNC_CODES:
        print(f'  i 功能码 {fc:02X} = {FUNC_CODES[fc]}')
    else:
        print(f'  ⚠ 功能码 {fc:02X} 不是本协议用到的 (03/04/06/10)')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    if len(sys.argv) > 1:                      # 命令行参数:算一次就退出
        data = parse_bytes(' '.join(sys.argv[1:]))
        if data:
            show(data)
        return

    print('Modbus CRC 计算器 — 输入指令前半段(如 0A 04 00 29 00 02),q 退出')
    while True:
        try:
            line = input('\n> ').strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line or line.lower() in ('q', 'quit', 'exit'):
            break
        data = parse_bytes(line)
        if data:
            show(data)


if __name__ == '__main__':
    main()
