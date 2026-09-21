def crc16(data: bytes) -> bytes:
    """Modbus CRC16,低字节在前"""
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return bytes([crc & 0xFF, crc >> 8])

if __name__ == '__main__':
    print(crc16(bytes.fromhex('0A 04 00 29 00 02')).hex(' ').upper())
