import serial
import struct
import time

TEMPERATURE_SCALE = 1000.0  # 协议温度为毫摄氏度

class Laser780:
    HEAD = 0x50
    TAIL = (0x0D, 0x0A)

    def __init__(self, port, baudrate=115200, log_func=print):
        self.serial = serial.Serial(port, baudrate, timeout=1)
        self.log = log_func

    def calculate_crc(self, data: bytes):
        """计算校验和"""
        crc0 = sum(data) & 0xFF
        crc1 = 0
        for b in data:
            crc1 ^= b
        return crc0, crc1

    def send_command(self, m_add: int, s_add: int, cmd: int, data: bytes = b'') -> bytes:
        """发送帧并接收回复"""
        frame = bytearray()
        frame.append(self.HEAD)
        frame.append(m_add)
        frame.append(s_add)
        frame.append(cmd)
        frame.append(len(data))
        frame.extend(data)

        # 计算CRC
        crc0, crc1 = self.calculate_crc(frame[1:])

        frame.append(crc0)
        frame.append(crc1)
        frame.extend(self.TAIL)

        # 发送
        self.serial.write(frame)
        # 接收
        response = self.serial.read(256)
        return response

    def query_params(self):
        """查询参数 - 0xA9指令"""
        response = self.send_command(0x00, 0x64, 0xA9)
        return response

    def parse_query_response(self, response: bytes):
        """解析0xA9查询回复"""
        if len(response) != 49:
            self.log(f"[串口] 响应长度不足: {len(response)}")
            return None

        data_length = response[4]
        if data_length != 40:
            self.log(f"[串口] 数据长度异常: {data_length}")
            return None
        if response[:4] != bytes([self.HEAD, 0x00, 0x64, 0xB7]) or response[-2:] != bytes(self.TAIL):
            self.log("[串口] 响应帧头、地址、命令或帧尾异常")
            return None
        if bytes(self.calculate_crc(response[1:-4])) != response[-4:-2]:
            self.log("[串口] 响应校验失败")
            return None

        data = response[5: 5+data_length]

        try:
            params = {
                # 设置值
                "temp_diode_set": struct.unpack('>H', data[0:2])[0] / TEMPERATURE_SCALE,
                "temp_grating_set": struct.unpack('>H', data[2:4])[0] / TEMPERATURE_SCALE,
                'current_set': struct.unpack('>H', data[4:6])[0],
                'current_backup_set': struct.unpack('>H', data[6:8])[0],
                'power_set': struct.unpack('>H', data[8:10])[0],
                'hv': data[10],
                'ps_on': data[11],
                'nr_on': data[12],
                'current_on': data[13],
                
                # 实际值
                'current_backup_act': struct.unpack('>H', bytes([data[14], data[17]]))[0],  # 字节20+23
                'temp_diode_act': struct.unpack('>H', data[15:17])[0] / TEMPERATURE_SCALE,
                'temp_grating_act': struct.unpack('>H', data[18:20])[0] / TEMPERATURE_SCALE,
                'temp_grating_flag': data[20],
                'temp_case': struct.unpack('>H', data[21:23])[0] / TEMPERATURE_SCALE,
                'current_act': struct.unpack('>H', data[23:25])[0],
                'current_flag': data[25],
                
                # 其他
                'hours': (data[26] << 16) | (data[27] << 8) | data[28],
                'minutes': data[29],
                'pd1': (data[31] << 16) | (data[32] << 8) | data[33],  # 3字节: 协议字节37-39 (硬件实际)
                'pd2': struct.unpack('>H', data[34:36])[0],
                'power_pd': struct.unpack('>H', data[36:38])[0],
                'untidrift_mode': data[38],
                'tempfeedback_mode': data[39] 
            }
            return params
        except Exception as e:
            self.log(f"解析失败: {e}")
            return None

    def Params_Get(self):
        """读参数"""
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            if params is None:
                return None
            print("读取电流1:", params.get('current_act'))
            print("读取电流2:", params.get('current_backup_act'))
            print("读取温度:", params.get('temp_grating_act'))
            print("读取二极管1温度:", params.get('temp_diode_act'))
            print("读取Power1:", params.get('pd1'))
            print("读取Power2:", params.get('pd2'))
            print("读取Power3:", params.get('power_pd'))
            print("读取箱温度:", params.get('temp_case'))
            return params
        except Exception as e:
            self.log(f"[串口] 电流1读取失败: {e}")
            return None

if __name__ == '__main__':
    laser = Laser780('COM11', 115200)
    x = 10
    while(x):
        
        laser.Params_Get()
        print("="*20)

        x -= 1
