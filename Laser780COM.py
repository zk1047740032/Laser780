import serial
import struct

class Laser780:
    """通过780通讯协议直接读取数据"""
    HEAD = 0x50
    TAIL = (0x0D, 0x0A)
    
    def __init__(self, port='COM11', baudrate=115200, log_func=print):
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
        """发送指令并接收回复"""
        # 构建帧
        frame = bytearray()
        frame.append(self.HEAD)
        frame.append(m_add)
        frame.append(s_add)
        frame.append(cmd)
        frame.append(len(data))
        frame.extend(data)
        
        # 计算CRC
        crc0, crc1 = self.calculate_crc(frame[1:])  # 从M_ADD开始计算
        frame.append(crc0)
        frame.append(crc1)
        frame.extend(self.TAIL)
        
        # 发送
        self.serial.write(frame)
        
        # 接收回复
        response = self.serial.read(256)
        return response
    
    def query_params(self):
        """查询参数 - 0xA9指令"""
        response = self.send_command(0x00, 0x64, 0xA9)
        return response
    
    def parse_query_response(self, response: bytes):
        """解析0xA9查询回复"""
        if len(response) < 49:  # 最小长度验证
            self.log(f"[串口] 响应长度不足: {len(response)}")
            return None
        
        # 提取数据区
        data_length = response[4]
        if data_length != 40:
            self.log(f"[串口] 数据长度异常: {data_length}")
            return None
        
        data = response[5:5+data_length]
        
        # 解析具体参数
        try:
            params = {
                # 设置值
                'temp_diode_set': struct.unpack('>H', data[0:2])[0] / 100,
                'temp_grating_set': struct.unpack('>H', data[2:4])[0] / 100,
                'current_set': struct.unpack('>H', data[4:6])[0],
                'current_backup_set': struct.unpack('>H', data[6:8])[0],
                'power_set': struct.unpack('>H', data[8:10])[0],
                'hv': data[10],
                'ps_on': data[11],
                'nr_on': data[12],
                'current_on': data[13],
                
                # 实际值
                'current_backup_act': struct.unpack('>H', data[14:16])[0],
                'temp_diode_act': struct.unpack('>H', data[16:18])[0] / 100,
                'temp_grating_act': struct.unpack('>H', data[18:20])[0] / 100,
                'temp_grating_flag': data[20],
                'temp_case': struct.unpack('>H', data[21:23])[0] / 100,  # Box Temp
                'current_act': struct.unpack('>H', data[23:25])[0],
                'current_flag': data[25],
                
                # 其他
                'hours': (data[26] << 16) | (data[27] << 8) | data[28],
                'minutes': data[29],
                'pd1': struct.unpack('>H', data[32:34])[0],
                'pd2': struct.unpack('>H', data[34:36])[0],
                'power_pd': struct.unpack('>H', data[36:38])[0],
                'untidrift_mode': data[38],
                'tempfeedback_mode': data[39]
            }
            return params
        except Exception as e:
            self.log(f"[串口] 解析数据失败: {e}")
            return None
    
    def Current1_Act(self):
        """读取电流1实际值"""
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            if params:
                return params.get('current_act')
            return None
        except Exception as e:
            self.log(f"[串口] 电流1读取失败: {e}")
            return None
    
    def Current2_Act(self):
        """读取电流2实际值"""
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            if params:
                return params.get('current_backup_act')
            return None
        except Exception as e:
            self.log(f"[串口] 电流2读取失败: {e}")
            return None
    
    def Temperature_Act(self):
        """读取光栅温度实际值"""
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            if params:
                return params.get('temp_grating_act')
            return None
        except Exception as e:
            self.log(f"[串口] 温度读取失败: {e}")
            return None
    
    def Diode1_Temp(self):
        """读取二极管1温度"""
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            if params:
                return params.get('temp_diode_act')
            return None
        except Exception as e:
            self.log(f"[串口] 二极管1温度读取失败: {e}")
            return None
    
    def Power1(self):
        """读取PD1值"""
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            if params:
                return params.get('pd1')
            return None
        except Exception as e:
            self.log(f"[串口] Power1读取失败: {e}")
            return None
    
    def Power2(self):
        """读取PD2值"""
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            if params:
                return params.get('pd2')
            return None
        except Exception as e:
            self.log(f"[串口] Power2读取失败: {e}")
            return None
    
    def Power3(self):
        """读取功率PD值"""
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            if params:
                return params.get('power_pd')
            return None
        except Exception as e:
            self.log(f"[串口] Power3读取失败: {e}")
            return None
    
    def Box_Temp(self):
        """读取箱温度"""
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            if params:
                return params.get('temp_case')
            return None
        except Exception as e:
            self.log(f"[串口] Box Temp读取失败: {e}")
            return None


# 使用示例
if __name__ == '__main__':
    laser = Laser780('COM11', 115200)
    
    print("读取电流1:", laser.Current1_Act())
    print("读取电流2:", laser.Current2_Act())
    print("读取温度:", laser.Temperature_Act())
    print("读取二极管1温度:", laser.Diode1_Temp())
    print("读取Power1:", laser.Power1())
    print("读取Power2:", laser.Power2())
    print("读取Power3:", laser.Power3())
    print("读取箱温度:", laser.Box_Temp())

"""
(.venv) PS D:\Coding\Project\Laser780> & d:/Coding/Project/Laser780/.venv/Scripts/python.exe d:/Coding/Project/Laser780/Laser780COM.py
Traceback (most recent call last):
  File "d:\Coding\Project\Laser780\Laser780COM.py", line 200, in <module>
    laser = Laser780('COM9', 115200)
  File "d:\Coding\Project\Laser780\Laser780COM.py", line 10, in __init__
    self.serial = serial.Serial(port, baudrate, timeout=1)
                  ~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "D:\Coding\Project\Laser780\.venv\Lib\site-packages\serial\serialwin32.py", line 33, in __init__
    super(Serial, self).__init__(*args, **kwargs)
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^
  File "D:\Coding\Project\Laser780\.venv\Lib\site-packages\serial\serialutil.py", line 244, in __init__
    self.open()
    ~~~~~~~~~^^
  File "D:\Coding\Project\Laser780\.venv\Lib\site-packages\serial\serialwin32.py", line 64, in open
    raise SerialException("could not open port {!r}: {!r}".format(self.portstr, ctypes.WinError()))
serial.serialutil.SerialException: could not open port 'COM9': PermissionError(13, '拒绝访问。', None, 5)
"""