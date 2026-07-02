import os
import csv
import json
import sys
import time
import struct
import tkinter as tk
import winsound
from tkinter import ttk, filedialog, messagebox
from datetime import datetime
from threading import Thread, Event, Lock

try:
    import serial
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False
    print("[错误] 导入pyserial失败，请运行: pip install pyserial")

# ─── 激光器串口直连类（从 Laser780COM.py 移植）──────────────────────────────

class Laser780:
    """通过780通讯协议直接读取激光器数据"""
    HEAD = 0x50
    TAIL = (0x0D, 0x0A)

    def __init__(self, port='COM11', baudrate=115200, addr=0x00, log_func=print):
        self.port = port
        self.baudrate = baudrate
        self.addr = addr  # 激光器地址，4个激光器可不同
        self.log = log_func
        self.serial = None
        self._lock = Lock()  # 串口操作线程安全

    def open(self):
        """打开串口"""
        try:
            self.serial = serial.Serial(self.port, self.baudrate, timeout=1)
            self.log(f"[激光器:{self.addr}] 串口 {self.port} 已打开 (波特率:{self.baudrate})")
            return True
        except Exception as e:
            self.log(f"[激光器:{self.addr}] 串口 {self.port} 打开失败: {e}")
            return False

    def close(self):
        """关闭串口"""
        if self.serial and self.serial.is_open:
            self.serial.close()
            self.log(f"[激光器:{self.addr}] 串口 {self.port} 已关闭")

    def calculate_crc(self, data: bytes):
        """计算校验和"""
        crc0 = sum(data) & 0xFF
        crc1 = 0
        for b in data:
            crc1 ^= b
        return crc0, crc1

    def send_command(self, m_add: int, s_add: int, cmd: int, data: bytes = b'') -> bytes:
        """发送指令并接收回复"""
        if not self.serial or not self.serial.is_open:
            return b''

        frame = bytearray()
        frame.append(self.HEAD)
        frame.append(m_add)
        frame.append(s_add)
        frame.append(cmd)
        frame.append(len(data))
        frame.extend(data)

        crc0, crc1 = self.calculate_crc(frame[1:])
        frame.append(crc0)
        frame.append(crc1)
        frame.extend(self.TAIL)

        with self._lock:
            self.serial.write(frame)
            response = self.serial.read(256)

        return response

    def query_params(self):
        """查询参数 - 0xA9指令"""
        response = self.send_command(0x00, 0x64, 0xA9)
        return response

    def parse_query_response(self, response: bytes):
        """解析0xA9查询回复"""
        if len(response) < 49:
            self.log(f"[激光器:{self.addr}] 响应长度不足: {len(response)}")
            return None

        data_length = response[4]
        if data_length != 40:
            self.log(f"[激光器:{self.addr}] 数据长度异常: {data_length}")
            return None

        data = response[5:5 + data_length]

        try:
            params = {
                'temp_diode_set': struct.unpack('>H', data[0:2])[0] / 100,
                'temp_grating_set': struct.unpack('>H', data[2:4])[0] / 100,
                'current_set': struct.unpack('>H', data[4:6])[0],
                'current_backup_set': struct.unpack('>H', data[6:8])[0],
                'power_set': struct.unpack('>H', data[8:10])[0],
                'hv': data[10],
                'ps_on': data[11],
                'nr_on': data[12],
                'current_on': data[13],

                'current_backup_act': struct.unpack('>H', data[14:16])[0],
                'temp_diode_act': struct.unpack('>H', data[16:18])[0] / 100,
                'temp_grating_act': struct.unpack('>H', data[18:20])[0] / 100,
                'temp_grating_flag': data[20],
                'temp_case': struct.unpack('>H', data[21:23])[0] / 100,
                'current_act': struct.unpack('>H', data[23:25])[0],
                'current_flag': data[25],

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
            self.log(f"[激光器:{self.addr}] 解析数据失败: {e}")
            return None

    # ── 各参数读取方法 ──

    def Current1_Act(self):
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            return params.get('current_act') if params else None
        except Exception as e:
            self.log(f"[激光器:{self.addr}] 电流1读取失败: {e}")
            return None

    def Current2_Act(self):
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            return params.get('current_backup_act') if params else None
        except Exception as e:
            self.log(f"[激光器:{self.addr}] 电流2读取失败: {e}")
            return None

    def Temperature_Act(self):
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            return params.get('temp_grating_act') if params else None
        except Exception as e:
            self.log(f"[激光器:{self.addr}] 温度读取失败: {e}")
            return None

    def Diode1_Temp(self):
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            return params.get('temp_diode_act') if params else None
        except Exception as e:
            self.log(f"[激光器:{self.addr}] 二极管温度读取失败: {e}")
            return None

    def Power1(self):
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            return params.get('pd1') if params else None
        except Exception as e:
            self.log(f"[激光器:{self.addr}] PD1读取失败: {e}")
            return None

    def Power2(self):
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            return params.get('pd2') if params else None
        except Exception as e:
            self.log(f"[激光器:{self.addr}] PD2读取失败: {e}")
            return None

    def Power(self):
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            return params.get('power_pd') if params else None
        except Exception as e:
            self.log(f"[激光器:{self.addr}] Power读取失败: {e}")
            return None

    def Box_Temp(self):
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            return params.get('temp_case') if params else None
        except Exception as e:
            self.log(f"[激光器:{self.addr}] 箱温度读取失败: {e}")
            return None

    def is_ps_on(self):
        """激光器是否处于开启状态"""
        try:
            response = self.query_params()
            params = self.parse_query_response(response)
            return bool(params.get('ps_on', 0)) if params else None
        except Exception:
            return None

    def laser_off(self):
        """
        关闭激光器
        通过写指令将 current_on 置 0
        注：写指令码基于协议推测，实际部署时需与激光器协议文档确认
        """
        try:
            # 发送写指令: 将 current_on 位置设为 0
            # cmd=0xA8 为推测的参数写入指令，data[13]=0 表示 current_on=0
            response = self.send_command(0x00, 0x64, 0xA8, bytes([0x0D, 0x00]))
            if response:
                self.log(f"[激光器:{self.addr}] 已发送关闭指令")
                return True
            return False
        except Exception as e:
            self.log(f"[激光器:{self.addr}] 关闭激光器失败: {e}")
            return False


# ─── 功率计 RS485 总线类（Modbus RTU）─────────────────────────────────────

class PowerMeterRS485:
    """
    RS485 总线上的功率计轮询管理器
    使用 Modbus RTU 协议，支持 1-32 个从机
    """

    # Modbus RTU 帧常量
    FUNC_READ_INPUT_REG = 0x04      # 读输入寄存器
    FUNC_READ_HOLDING_REG = 0x03    # 读保持寄存器

    def __init__(self, port, baudrate=921600, slave_ids=None,
                 reg_addr=0x0000, reg_count=2, data_format='float32',
                 log_func=print):
        """
        port: RS485 转 USB 串口号
        baudrate: 波特率（默认 921600）
        slave_ids: 从机地址列表，默认 1-32
        reg_addr: 功率值寄存器起始地址
        reg_count: 寄存器数量（float32 需要 2 个）
        data_format: 'float32' | 'uint16' | 'int32'
        """
        self.port = port
        self.baudrate = baudrate
        self.slave_ids = slave_ids if slave_ids is not None else list(range(1, 33))
        self.reg_addr = reg_addr
        self.reg_count = reg_count
        self.data_format = data_format
        self.log = log_func
        self.serial = None
        self._lock = Lock()
        self._connected = False

    def open(self):
        """打开 RS485 串口"""
        try:
            self.serial = serial.Serial(
                self.port,
                baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.1  # 100ms 超时，针对高波特率
            )
            self._connected = True
            self.log(f"[功率计总线] RS485端口 {self.port} 已打开 (波特率:{self.baudrate})")
            return True
        except Exception as e:
            self.log(f"[功率计总线] RS485端口 {self.port} 打开失败: {e}")
            return False

    def close(self):
        """关闭 RS485 串口"""
        if self.serial and self.serial.is_open:
            self.serial.close()
            self._connected = False
            self.log(f"[功率计总线] RS485端口 {self.port} 已关闭")

    @staticmethod
    def _modbus_crc(data: bytes) -> int:
        """Modbus RTU CRC-16 校验"""
        crc = 0xFFFF
        for byte in data:
            crc ^= byte
            for _ in range(8):
                if crc & 1:
                    crc = (crc >> 1) ^ 0xA001
                else:
                    crc >>= 1
        return crc

    def _build_request(self, slave_id: int) -> bytes:
        """构建 Modbus RTU 读寄存器请求帧"""
        frame = bytearray()
        frame.append(slave_id)
        frame.append(self.FUNC_READ_INPUT_REG)
        frame.append((self.reg_addr >> 8) & 0xFF)
        frame.append(self.reg_addr & 0xFF)
        frame.append((self.reg_count >> 8) & 0xFF)
        frame.append(self.reg_count & 0xFF)
        crc = self._modbus_crc(bytes(frame))
        frame.append(crc & 0xFF)
        frame.append((crc >> 8) & 0xFF)
        return bytes(frame)

    def _parse_response(self, response: bytes, slave_id: int):
        """解析 Modbus RTU 响应，返回功率值（mW）"""
        if len(response) < 5:
            return None

        # 验证地址和功能码
        if response[0] != slave_id:
            return None
        if response[1] & 0x80:
            # 异常响应
            exc_code = response[2] if len(response) > 2 else 0
            self.log(f"[功率计:{slave_id}] Modbus异常码: 0x{exc_code:02X}")
            return None

        byte_count = response[2]
        data = response[3:3 + byte_count]

        if len(data) < self.reg_count * 2:
            return None

        try:
            if self.data_format == 'float32' and self.reg_count >= 2:
                # 大端序 float32 (2个16位寄存器)
                raw_bytes = data[0:4]
                value = struct.unpack('>f', raw_bytes)[0]
            elif self.data_format == 'uint16':
                value = struct.unpack('>H', data[0:2])[0]
            elif self.data_format == 'int32' and self.reg_count >= 2:
                value = struct.unpack('>i', data[0:4])[0]
            else:
                # 默认按 uint16 处理
                value = struct.unpack('>H', data[0:2])[0]
            return round(value, 6)
        except Exception as e:
            self.log(f"[功率计:{slave_id}] 数据解析失败: {e}")
            return None

    def read_power(self, slave_id: int):
        """读取单个功率计的功率值"""
        if not self._connected:
            return None

        request = self._build_request(slave_id)

        with self._lock:
            try:
                self.serial.reset_input_buffer()
                self.serial.write(request)
                # 预期响应: addr(1) + func(1) + byte_count(1) + data(N) + crc(2)
                expected_len = 3 + self.reg_count * 2 + 2
                response = self.serial.read(expected_len)
                if not response:
                    return None
                return self._parse_response(response, slave_id)
            except Exception as e:
                self.log(f"[功率计:{slave_id}] 读取失败: {e}")
                return None

    def poll_all(self):
        """
        轮询所有功率计
        返回: {slave_id: power_value, ...}  失败时为 None
        """
        results = {}
        for sid in self.slave_ids:
            results[sid] = self.read_power(sid)
        return results

    def scan_bus(self):
        """扫描 RS485 总线，返回在线的从机地址列表"""
        online = []
        for sid in self.slave_ids:
            power = self.read_power(sid)
            if power is not None:
                online.append(sid)
        return online


# ─── 功率计 DLL 备选方案（LBTEK 原厂 DLL）─────────────────────────────────

class PowerMeterDLL:
    """
    备用方案：通过 LBTEK OpticalPowerLibrary.dll 读取功率计
    适用于原厂 USB 连接或 DLL 支持的 RS485 转换器
    """

    def __init__(self, dll_path=None, log_func=print):
        self.log = log_func
        self.dll = None
        self.device_ids = []
        self._opened_devices = []

        if dll_path is None:
            dll_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "dll", "OpticalPowerLibrary.dll")

        if not os.path.exists(dll_path):
            self.log(f"[功率计DLL] DLL未找到: {dll_path}")
            return

        try:
            import ctypes
            from ctypes import c_int, c_double, c_longlong, POINTER, byref
            self.ctypes = ctypes
            self.c_int = c_int
            self.c_double = c_double
            self.c_longlong = c_longlong
            self.byref = byref
            self.POINTER = POINTER

            self.dll = ctypes.CDLL(dll_path)

            # 设置函数签名
            self.dll.scanDev.argtypes = [POINTER(c_int), c_int]
            self.dll.scanDev.restype = c_int
            self.dll.openDev.argtypes = [c_int]
            self.dll.openDev.restype = c_int
            self.dll.closeDev.argtypes = [c_int]
            self.dll.closeDev.restype = c_int
            self.dll.startTransfer.argtypes = [c_int]
            self.dll.startTransfer.restype = c_int
            self.dll.stopTransfer.argtypes = [c_int]
            self.dll.stopTransfer.restype = c_int
            self.dll.getSingleData.argtypes = [c_int, POINTER(c_double), POINTER(c_int)]
            self.dll.getSingleData.restype = c_int
            self.dll.releaseDev.argtypes = []
            self.dll.releaseDev.restype = c_int

            self.log("[功率计DLL] DLL已加载")
        except Exception as e:
            self.log(f"[功率计DLL] DLL加载失败: {e}")
            self.dll = None

    def is_available(self):
        return self.dll is not None

    def scan_and_open(self, max_devices=32):
        """扫描并打开所有设备"""
        if not self.dll:
            return False

        dev_list = (self.c_int * max_devices)()
        num = self.dll.scanDev(dev_list, max_devices)
        if num <= 0:
            self.log(f"[功率计DLL] 未扫描到设备")
            return False

        self.device_ids = [dev_list[i] for i in range(num)]
        self.log(f"[功率计DLL] 扫描到 {num} 个设备: {self.device_ids}")

        for dev_id in self.device_ids:
            ret = self.dll.openDev(dev_id)
            if ret >= 0:
                self._opened_devices.append(dev_id)
                self.dll.startTransfer(dev_id)
            else:
                self.log(f"[功率计DLL] 打开设备 {dev_id} 失败: {ret}")

        return len(self._opened_devices) > 0

    def read_power(self, dev_id):
        """读取单个设备功率"""
        if not self.dll or dev_id not in self._opened_devices:
            return None
        power_val = self.c_double()
        msec = self.c_int()
        ret = self.dll.getSingleData(dev_id, self.byref(power_val), self.byref(msec))
        if ret == 0:
            return power_val.value / 1e9  # nW → W?  根据实际 DLL 返回单位调整
        return None

    def poll_all(self):
        """轮询所有功率计"""
        results = {}
        for dev_id in self._opened_devices:
            results[dev_id] = self.read_power(dev_id)
        return results

    def close_all(self):
        """关闭所有设备"""
        if not self.dll:
            return
        for dev_id in self._opened_devices:
            self.dll.stopTransfer(dev_id)
            self.dll.closeDev(dev_id)
        self.dll.releaseDev()
        self._opened_devices.clear()
        self.log("[功率计DLL] 所有设备已关闭")


# ─── 主程序 GUI ───────────────────────────────────────────────────────────

class LaserMeterApp:
    if getattr(sys, 'frozen', False):
        CONFIG_PATH = os.path.join(os.path.dirname(sys.executable), "config.json")
    else:
        CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

    # 激光器默认参数
    LASER_COUNT = 4
    DEFAULT_LASER_PORTS = ['COM11', 'COM12', 'COM13', 'COM14']
    DEFAULT_LASER_BAUDRATES = [115200] * 4
    DEFAULT_LASER_ADDRS = [0, 1, 2, 3]

    # 功率计默认参数
    DEFAULT_METER_COUNT = 32
    DEFAULT_METER_PORT = 'COM20'
    DEFAULT_METER_BAUDRATE = 921600
    DEFAULT_METER_MODE = 'modbus'  # 'modbus' | 'dll'

    def __init__(self, root):
        self.root = root
        self.root.title("光纤-裸板780老化监控 V2 (4激光器+32功率计)")
        self.root.geometry("1200x1280")

        # ── 运行状态 ──
        self.running = False
        self.collection_thread = None
        self.stop_event = Event()
        self.data_count = 0
        self.start_time = None

        # ── 设备实例 ──
        self.lasers = []             # list[Laser780]
        self.power_meter = None      # PowerMeterRS485 | PowerMeterDLL

        # ── 预警状态 ──
        self.warning_active = False
        self.warning_time = None
        self.warning_delay_minutes = 10
        self.laser_off_clicked = False
        self.alarm_threshold = 0.1
        self.alarm_thread = None
        self.alarm_running = False
        self.pause_event = Event()
        self.total_paused_seconds = 0
        self.pause_start_time = None

        self._setup_ui()
        self._load_config()

    # ─── UI 构建 ────────────────────────────────────────────────────────

    def _setup_ui(self):
        main_paned = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_paned.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        left_frame = ttk.Frame(main_paned, width=480)
        main_paned.add(left_frame, weight=0)

        right_frame = ttk.Frame(main_paned)
        main_paned.add(right_frame, weight=1)

        self._setup_left_panel(left_frame)
        self._setup_right_panel(right_frame)

    def _setup_left_panel(self, parent):
        """左侧设置面板"""
        # 使用 Canvas + Scrollbar 确保内容可滚动
        canvas = tk.Canvas(parent, width=470, highlightthickness=0)
        scrollbar = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=canvas.yview)
        scroll_frame = ttk.Frame(canvas)

        scroll_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # 鼠标滚轮支持
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)

        # ── 标题 ──
        ttk.Label(scroll_frame, text="参数设置 V2",
                  font=("Microsoft YaHei", 14, "bold")).pack(pady=(0, 15))

        # ── 文件设置 ──
        file_frame = ttk.LabelFrame(scroll_frame, text="文件设置", padding=10)
        file_frame.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(file_frame, text="保存路径:").pack(anchor=tk.W)
        file_input_frame = ttk.Frame(file_frame)
        file_input_frame.pack(fill=tk.X, pady=(5, 0))
        self.file_path_var = tk.StringVar(
            value=os.path.join(os.getcwd(), f"laser_power_data_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"))
        ttk.Entry(file_input_frame, textvariable=self.file_path_var).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(file_input_frame, text="浏览", command=self._browse_file).pack(side=tk.LEFT)

        # ── 激光器串口设置 ──
        laser_frame = ttk.LabelFrame(scroll_frame, text="激光器串口设置 (4路)", padding=10)
        laser_frame.pack(fill=tk.X, pady=(0, 10))

        self.laser_port_vars = []
        self.laser_baud_vars = []

        for i in range(self.LASER_COUNT):
            row_frame = ttk.Frame(laser_frame)
            row_frame.pack(fill=tk.X, pady=2)
            ttk.Label(row_frame, text=f"激光器{i+1}:", width=8).pack(side=tk.LEFT)

            port_var = tk.StringVar(value=self.DEFAULT_LASER_PORTS[i])
            ttk.Entry(row_frame, textvariable=port_var, width=10).pack(side=tk.LEFT, padx=(0, 5))
            self.laser_port_vars.append(port_var)

            ttk.Label(row_frame, text="波特率:").pack(side=tk.LEFT)
            baud_var = tk.IntVar(value=self.DEFAULT_LASER_BAUDRATES[i])
            baud_combo = ttk.Combobox(row_frame, textvariable=baud_var,
                                       values=[9600, 19200, 38400, 57600, 115200, 230400],
                                       width=7, state='readonly')
            baud_combo.pack(side=tk.LEFT, padx=(2, 0))
            self.laser_baud_vars.append(baud_var)

        # ── 功率计 RS485 设置 ──
        meter_frame = ttk.LabelFrame(scroll_frame, text="功率计 RS485 设置", padding=10)
        meter_frame.pack(fill=tk.X, pady=(0, 10))

        # 通信方式
        mode_frame = ttk.Frame(meter_frame)
        mode_frame.pack(fill=tk.X, pady=(0, 5))
        ttk.Label(mode_frame, text="通信方式:").pack(side=tk.LEFT)
        self.meter_mode_var = tk.StringVar(value=self.DEFAULT_METER_MODE)
        mode_combo = ttk.Combobox(mode_frame, textvariable=self.meter_mode_var,
                                   values=['modbus', 'dll'], width=8, state='readonly')
        mode_combo.pack(side=tk.LEFT, padx=(5, 0))

        # RS485 端口
        port_row = ttk.Frame(meter_frame)
        port_row.pack(fill=tk.X, pady=2)
        ttk.Label(port_row, text="RS485端口:").pack(side=tk.LEFT)
        self.meter_port_var = tk.StringVar(value=self.DEFAULT_METER_PORT)
        ttk.Entry(port_row, textvariable=self.meter_port_var, width=12).pack(side=tk.LEFT, padx=(5, 0))
        ttk.Label(port_row, text="波特率:").pack(side=tk.LEFT, padx=(10, 0))
        self.meter_baud_var = tk.IntVar(value=self.DEFAULT_METER_BAUDRATE)
        baud_combo = ttk.Combobox(port_row, textvariable=self.meter_baud_var,
                                   values=[9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600],
                                   width=7, state='readonly')
        baud_combo.pack(side=tk.LEFT, padx=(2, 0))

        # 功率计数量
        count_row = ttk.Frame(meter_frame)
        count_row.pack(fill=tk.X, pady=(5, 0))
        ttk.Label(count_row, text="功率计数量:").pack(side=tk.LEFT)
        self.meter_count_var = tk.IntVar(value=self.DEFAULT_METER_COUNT)
        meter_spin = ttk.Spinbox(count_row, from_=1, to=32, textvariable=self.meter_count_var, width=5)
        meter_spin.pack(side=tk.RIGHT)
        ttk.Label(count_row, text="(1-32)").pack(side=tk.RIGHT, padx=(0, 5))

        # DLL 路径（仅 DLL 模式使用）
        dll_row = ttk.Frame(meter_frame)
        dll_row.pack(fill=tk.X, pady=(5, 0))
        ttk.Label(dll_row, text="DLL路径:").pack(side=tk.LEFT)
        self.dll_path_var = tk.StringVar(
            value=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dll", "OpticalPowerLibrary.dll"))
        ttk.Entry(dll_row, textvariable=self.dll_path_var, width=30).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(5, 0))

        # Modbus 寄存器设置
        reg_frame = ttk.Frame(meter_frame)
        reg_frame.pack(fill=tk.X, pady=(5, 0))
        ttk.Label(reg_frame, text="寄存器地址(Hex):").pack(side=tk.LEFT)
        self.reg_addr_var = tk.StringVar(value="0x0000")
        ttk.Entry(reg_frame, textvariable=self.reg_addr_var, width=8).pack(side=tk.LEFT, padx=(5, 0))
        ttk.Label(reg_frame, text="数据格式:").pack(side=tk.LEFT, padx=(10, 0))
        self.data_fmt_var = tk.StringVar(value='float32')
        fmt_combo = ttk.Combobox(reg_frame, textvariable=self.data_fmt_var,
                                  values=['float32', 'uint16', 'int32'], width=7, state='readonly')
        fmt_combo.pack(side=tk.LEFT, padx=(2, 0))

        # ── 监控参数 ──
        settings_frame = ttk.LabelFrame(scroll_frame, text="监控参数", padding=10)
        settings_frame.pack(fill=tk.X, pady=(0, 10))

        runtime_frame = ttk.Frame(settings_frame)
        runtime_frame.pack(fill=tk.X, pady=(0, 5))
        ttk.Label(runtime_frame, text="运行时间 (小时):").pack(side=tk.LEFT)
        self.runtime_var = tk.IntVar(value=24)
        ttk.Spinbox(runtime_frame, from_=1, to=168, textvariable=self.runtime_var, width=10).pack(side=tk.RIGHT)

        interval_frame = ttk.Frame(settings_frame)
        interval_frame.pack(fill=tk.X)
        ttk.Label(interval_frame, text="采集间隔 (秒):").pack(side=tk.LEFT)
        self.interval_var = tk.IntVar(value=1)
        ttk.Spinbox(interval_frame, from_=1, to=60, textvariable=self.interval_var, width=10).pack(side=tk.RIGHT)

        # ── 预警设置 ──
        warning_frame = ttk.LabelFrame(scroll_frame, text="预警设置", padding=10)
        warning_frame.pack(fill=tk.X, pady=(0, 10))

        ws_frame = ttk.Frame(warning_frame)
        ws_frame.pack(fill=tk.X)
        ttk.Label(ws_frame, text="预警状态:").pack(side=tk.LEFT)
        self.warning_label = tk.Label(ws_frame, text="状态正常", bg="green", fg="white",
                                       width=15, relief=tk.SUNKEN)
        self.warning_label.pack(side=tk.LEFT, padx=(5, 0))

        wd_frame = ttk.Frame(warning_frame)
        wd_frame.pack(fill=tk.X, pady=(5, 0))
        ttk.Label(wd_frame, text="预警延迟关闭 (分钟):").pack(side=tk.LEFT)
        self.warning_delay_var = tk.IntVar(value=10)
        ttk.Spinbox(wd_frame, from_=1, to=60, textvariable=self.warning_delay_var, width=5).pack(side=tk.RIGHT)

        at_frame = ttk.Frame(warning_frame)
        at_frame.pack(fill=tk.X, pady=(5, 0))
        ttk.Label(at_frame, text="报警阈值 (mW):").pack(side=tk.LEFT)
        self.alarm_threshold_var = tk.DoubleVar(value=0.1)
        ttk.Spinbox(at_frame, from_=0.01, to=10.0, increment=0.01,
                     textvariable=self.alarm_threshold_var, width=10).pack(side=tk.RIGHT)

        # ── 按钮区 ──
        button_frame = ttk.Frame(scroll_frame)
        button_frame.pack(pady=20)

        self.start_button = ttk.Button(button_frame, text="开始监控", command=self._start_monitor, width=10)
        self.start_button.pack(side=tk.LEFT, padx=3)
        self.continue_button = ttk.Button(button_frame, text="继续", command=self._continue_monitor,
                                           state=tk.DISABLED, width=10)
        self.continue_button.pack(side=tk.LEFT, padx=3)
        self.stop_button = ttk.Button(button_frame, text="停止监控", command=self._stop_monitor,
                                       state=tk.DISABLED, width=10)
        self.stop_button.pack(side=tk.LEFT, padx=3)
        self.save_button = ttk.Button(button_frame, text="保存参数", command=self._save_config, width=10)
        self.save_button.pack(side=tk.LEFT, padx=3)

        # ── 状态信息 ──
        status_frame = ttk.LabelFrame(scroll_frame, text="状态信息", padding=10)
        status_frame.pack(fill=tk.BOTH, expand=True)

        self.status_label = ttk.Label(status_frame, text="状态: 空闲", foreground="gray")
        self.status_label.pack(anchor=tk.W)
        self.data_count_label = ttk.Label(status_frame, text="已采集: 0 条数据")
        self.data_count_label.pack(anchor=tk.W, pady=(5, 0))
        self.elapsed_label = ttk.Label(status_frame, text="已运行: 0 秒")
        self.elapsed_label.pack(anchor=tk.W, pady=(5, 0))
        self.poll_time_label = ttk.Label(status_frame, text="上轮耗时: N/A", foreground="gray")
        self.poll_time_label.pack(anchor=tk.W, pady=(5, 0))

    def _setup_right_panel(self, parent):
        """右侧日志面板"""
        log_frame = ttk.Frame(parent)
        log_frame.pack(fill=tk.BOTH, expand=True)

        self.log_text = tk.Text(log_frame, wrap=tk.WORD, width=65, height=35)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        scrollbar = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text.config(yscrollcommand=scrollbar.set)

        self.log_text.tag_config("INFO", foreground="black")
        self.log_text.tag_config("WARNING", foreground="orange")
        self.log_text.tag_config("ERROR", foreground="red")
        self.log_text.tag_config("SUCCESS", foreground="green")
        self.log_text.tag_config("SYSTEM", foreground="blue")

        self._log_message("程序已初始化 V2 (4激光器 + 32功率计)", "SYSTEM")
        self._log_message("请设置参数后点击开始监控", "INFO")

    # ─── 日志 & 文件 ─────────────────────────────────────────────────────

    def _log_message(self, message, level="INFO"):
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_line = f"[{timestamp}] [{level}] {message}\n"
        self.log_text.insert(tk.END, log_line, level)
        self.log_text.see(tk.END)

    def _browse_file(self):
        file_path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV 文件", "*.csv"), ("所有文件", "*.*")],
            initialdir=os.getcwd()
        )
        if file_path:
            self.file_path_var.set(file_path)

    # ─── 配置存取 ────────────────────────────────────────────────────────

    def _save_config(self):
        config = {
            "laser_ports": [v.get() for v in self.laser_port_vars],
            "laser_baudrates": [v.get() for v in self.laser_baud_vars],
            "meter_mode": self.meter_mode_var.get(),
            "meter_port": self.meter_port_var.get(),
            "meter_baudrate": self.meter_baud_var.get(),
            "meter_count": self.meter_count_var.get(),
            "dll_path": self.dll_path_var.get(),
            "reg_addr": self.reg_addr_var.get(),
            "data_format": self.data_fmt_var.get(),
            "runtime_hours": self.runtime_var.get(),
            "interval_seconds": self.interval_var.get(),
            "warning_delay_minutes": self.warning_delay_var.get(),
            "alarm_threshold": self.alarm_threshold_var.get(),
        }
        try:
            with open(self.CONFIG_PATH, 'w', encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
            self._log_message("参数已保存到 config.json", "SUCCESS")
        except Exception as e:
            self._log_message(f"保存参数失败: {e}", "ERROR")

    def _load_config(self):
        if not os.path.exists(self.CONFIG_PATH):
            return
        try:
            with open(self.CONFIG_PATH, 'r', encoding='utf-8') as f:
                config = json.load(f)

            if "laser_ports" in config:
                for i, v in enumerate(config["laser_ports"]):
                    if i < len(self.laser_port_vars):
                        self.laser_port_vars[i].set(v)
            if "laser_baudrates" in config:
                for i, v in enumerate(config["laser_baudrates"]):
                    if i < len(self.laser_baud_vars):
                        self.laser_baud_vars[i].set(v)
            if "meter_mode" in config:
                self.meter_mode_var.set(config["meter_mode"])
            if "meter_port" in config:
                self.meter_port_var.set(config["meter_port"])
            if "meter_baudrate" in config:
                self.meter_baud_var.set(config["meter_baudrate"])
            if "meter_count" in config:
                self.meter_count_var.set(config["meter_count"])
            if "dll_path" in config:
                self.dll_path_var.set(config["dll_path"])
            if "reg_addr" in config:
                self.reg_addr_var.set(config["reg_addr"])
            if "data_format" in config:
                self.data_fmt_var.set(config["data_format"])
            if "runtime_hours" in config:
                self.runtime_var.set(config["runtime_hours"])
            if "interval_seconds" in config:
                self.interval_var.set(config["interval_seconds"])
            if "warning_delay_minutes" in config:
                self.warning_delay_var.set(config["warning_delay_minutes"])
            if "alarm_threshold" in config:
                self.alarm_threshold_var.set(config["alarm_threshold"])
            self._log_message("已加载 config.json", "INFO")
        except Exception as e:
            self._log_message(f"加载 config.json 失败: {e}", "WARNING")

    # ─── 设备初始化 ──────────────────────────────────────────────────────

    def _init_lasers(self):
        """初始化4路激光器串口连接"""
        self.lasers = []
        for i in range(self.LASER_COUNT):
            port = self.laser_port_vars[i].get()
            baudrate = self.laser_baud_vars[i].get()
            laser = Laser780(port=port, baudrate=baudrate, addr=i, log_func=self._log_message)
            if laser.open():
                self.lasers.append(laser)
                self._log_message(f"激光器{i+1} 已连接 ({port} @ {baudrate})", "SUCCESS")
            else:
                self._log_message(f"激光器{i+1} 连接失败 ({port})", "ERROR")
        return len(self.lasers) > 0

    def _init_power_meter(self):
        """初始化功率计总线"""
        mode = self.meter_mode_var.get()
        meter_count = self.meter_count_var.get()

        if mode == 'dll':
            # DLL 模式
            dll_path = self.dll_path_var.get()
            pm = PowerMeterDLL(dll_path=dll_path, log_func=self._log_message)
            if pm.is_available():
                if pm.scan_and_open(max_devices=meter_count):
                    self.power_meter = pm
                    self._log_message(f"DLL功率计已连接 ({len(pm._opened_devices)}个)", "SUCCESS")
                    return True
            self._log_message("DLL功率计连接失败", "ERROR")
            return False
        else:
            # Modbus RTU 模式
            port = self.meter_port_var.get()
            baudrate = self.meter_baud_var.get()
            try:
                reg_addr = int(self.reg_addr_var.get(), 16)
            except ValueError:
                reg_addr = 0x0000
            data_format = self.data_fmt_var.get()
            slave_ids = list(range(1, meter_count + 1))

            pm = PowerMeterRS485(
                port=port, baudrate=baudrate, slave_ids=slave_ids,
                reg_addr=reg_addr, data_format=data_format,
                log_func=self._log_message
            )
            if pm.open():
                self.power_meter = pm
                # 扫描总线确认在线设备
                online = pm.scan_bus()
                self._log_message(f"RS485功率计已连接 ({len(online)}/{meter_count}在线)", "SUCCESS")
                return True
            self._log_message("RS485功率计连接失败", "ERROR")
            return False

    def _shutdown_devices(self):
        """关闭所有设备"""
        for laser in self.lasers:
            try:
                laser.close()
            except Exception:
                pass
        self.lasers.clear()

        if self.power_meter:
            try:
                if isinstance(self.power_meter, PowerMeterDLL):
                    self.power_meter.close_all()
                else:
                    self.power_meter.close()
            except Exception:
                pass
            self.power_meter = None

    # ─── 启动 & 停止 ─────────────────────────────────────────────────────

    def _start_monitor(self):
        if not SERIAL_AVAILABLE:
            messagebox.showerror("错误", "pyserial未安装，无法继续\n请运行: pip install pyserial")
            return

        file_path = self.file_path_var.get()
        if not file_path:
            messagebox.showerror("错误", "请选择保存文件路径")
            return

        self._log_message("正在初始化设备连接...", "INFO")

        # 初始化激光器
        if not self._init_lasers():
            self._log_message("激光器连接失败，中止", "ERROR")
            self._shutdown_devices()
            return

        # 初始化功率计
        meter_count = self.meter_count_var.get()
        if not self._init_power_meter():
            self._log_message("功率计连接失败，中止", "ERROR")
            self._shutdown_devices()
            return

        runtime_hours = self.runtime_var.get()
        interval_seconds = self.interval_var.get()

        self._log_message(
            f"开始监控 (运行:{runtime_hours}h, 间隔:{interval_seconds}s, "
            f"激光器:{len(self.lasers)}路, 功率计:{meter_count}个)", "SUCCESS")
        self._log_message(f"数据保存至: {file_path}", "INFO")

        # 重置状态
        self.running = True
        self.stop_event.clear()
        self.data_count = 0
        self.start_time = time.time()
        self.warning_active = False
        self.warning_time = None
        self.warning_delay_minutes = self.warning_delay_var.get()
        self.alarm_threshold = self.alarm_threshold_var.get()
        self.laser_off_clicked = False
        self.pause_event.set()
        self.total_paused_seconds = 0
        self.pause_start_time = None

        self.warning_label.config(text="状态正常", bg="green")
        self.start_button.config(state=tk.DISABLED)
        self.continue_button.config(state=tk.DISABLED)
        self.stop_button.config(state=tk.NORMAL)
        self.status_label.config(text="状态: 监控中...", foreground="green")

        self.collection_thread = Thread(
            target=self._monitor_worker,
            args=(file_path, runtime_hours * 3600, interval_seconds, meter_count),
            daemon=True
        )
        self.collection_thread.start()

    def _stop_monitor(self):
        self._log_message("正在停止监控...", "WARNING")
        self.stop_event.set()
        self.running = False
        self.alarm_running = False

    def _on_monitor_stop(self):
        self.running = False
        self.alarm_running = False
        self.pause_event.set()
        self.warning_active = False
        self.start_button.config(state=tk.NORMAL)
        self.stop_button.config(state=tk.DISABLED)
        self.continue_button.config(state=tk.DISABLED)
        self.status_label.config(text="状态: 已停止", foreground="red")
        self._log_message("监控已停止", "SYSTEM")
        self.alarm_thread = None
        self._shutdown_devices()

    # ─── 采集工作线程 ────────────────────────────────────────────────────

    def _read_all_lasers(self):
        """并行读取4路激光器参数（实际为快速串行，每路约1-2ms）"""
        results = []
        for i, laser in enumerate(self.lasers):
            try:
                params = {
                    'current1': laser.Current1_Act(),
                    'current2': laser.Current2_Act(),
                    'temperature': laser.Temperature_Act(),
                    'diode_temp': laser.Diode1_Temp(),
                    'power1': laser.Power1(),
                    'power2': laser.Power2(),
                    'power': laser.Power(),
                    'box_temp': laser.Box_Temp(),
                }
                results.append(params)
            except Exception as e:
                self._log_message(f"激光器{i+1} 读取异常: {e}", "WARNING")
                results.append({
                    'current1': None, 'current2': None, 'temperature': None,
                    'diode_temp': None, 'power1': None, 'power2': None,
                    'power': None, 'box_temp': None,
                })
        return results

    def _monitor_worker(self, file_path, runtime_seconds, interval, meter_count):
        try:
            with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)

                # ── 构建 CSV 表头 ──
                csv_header = ["时间"]
                for li in range(1, self.LASER_COUNT + 1):
                    csv_header.extend([
                        f"激光器{li}_电流1", f"激光器{li}_电流2",
                        f"激光器{li}_温度", f"激光器{li}_二极管温度",
                        f"激光器{li}_PD1", f"激光器{li}_PD2",
                        f"激光器{li}_Power", f"激光器{li}_箱温度",
                    ])
                for mi in range(1, meter_count + 1):
                    csv_header.append(f"光学功率{mi}")
                writer.writerow(csv_header)

                worker_start = time.time()
                worker_paused_total = 0.0
                last_progress_log = 0

                while self.running:
                    effective_elapsed = time.time() - worker_start - worker_paused_total
                    if effective_elapsed >= runtime_seconds:
                        break
                    if self.stop_event.is_set():
                        break

                    # ── 预警倒计时 & 自动关闭 ──
                    if self.warning_active and not self.laser_off_clicked:
                        elapsed_since_warning = time.time() - self.warning_time
                        remaining_seconds = self.warning_delay_minutes * 60 - elapsed_since_warning
                        if remaining_seconds <= 0:
                            self.root.after(0, lambda:
                                self._log_message("延迟时间已到，正在关闭所有激光器...", "ERROR"))
                            all_off_ok = True
                            for i, laser in enumerate(self.lasers):
                                if not laser.laser_off():
                                    all_off_ok = False
                                    self.root.after(0, lambda idx=i:
                                        self._log_message(f"激光器{idx+1} 关闭失败", "ERROR"))
                            if all_off_ok or len(self.lasers) == 0:
                                self.laser_off_clicked = True
                            self.alarm_running = False
                            self.root.after(0, lambda:
                                self.warning_label.config(text="已关闭激光器", bg="red"))
                            self.root.after(0, lambda:
                                self._log_message("所有激光器已执行关闭", "ERROR"))
                        else:
                            self.root.after(0, lambda rem=int(remaining_seconds):
                                self.warning_label.config(text=f"等待关闭({rem}秒)", bg="orange"))

                    # ── 暂停等待 ──
                    if not self.pause_event.is_set():
                        pause_begin = time.time()
                        self.pause_event.wait(timeout=1.0)
                        worker_paused_total += time.time() - pause_begin
                        if not self.running or self.stop_event.is_set():
                            break
                        continue

                    loop_start_time = time.time()
                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                    # ── 1. 读取4路激光器 ──
                    laser_data = self._read_all_lasers()

                    # ── 2. 轮询32路功率计 ──
                    meter_results = {}
                    if self.power_meter:
                        meter_results = self.power_meter.poll_all()

                    # ── 3. 报警检测 ──
                    low_power_indices = []
                    if self.power_meter:
                        for sid, p in meter_results.items():
                            if p is None or (isinstance(p, (int, float)) and p < self.alarm_threshold):
                                low_power_indices.append(sid)

                    if low_power_indices and not self.warning_active:
                        self.warning_active = True
                        self.pause_event.clear()
                        self.pause_start_time = time.time()
                        self.warning_time = time.time()
                        low_str = ", ".join([f"P{i}" for i in low_power_indices[:10]])
                        if len(low_power_indices) > 10:
                            low_str += f" ...共{len(low_power_indices)}路"
                        self.root.after(0, lambda s=low_str:
                            self._log_message(f"预警！功率低于阈值({self.alarm_threshold}mW): {s}", "ERROR"))
                        self.root.after(0, lambda:
                            self.warning_label.config(text="功率异常！等待关闭...", bg="red"))
                        self.root.after(0, lambda:
                            self.continue_button.config(state=tk.NORMAL))
                        if self.alarm_thread is None:
                            self.alarm_running = True
                            self.alarm_thread = Thread(target=self._play_alarm_sound, daemon=True)
                            self.alarm_thread.start()

                    # ── 4. 写入 CSV ──
                    data_row = [timestamp]
                    for ld in laser_data:
                        data_row.extend([
                            ld['current1'], ld['current2'], ld['temperature'],
                            ld['diode_temp'], ld['power1'], ld['power2'],
                            ld['power'], ld['box_temp'],
                        ])

                    # 按从机地址顺序排列功率值
                    if self.power_meter:
                        sorted_ids = sorted(meter_results.keys())
                        for sid in sorted_ids:
                            data_row.append(meter_results[sid])
                    else:
                        data_row.extend([None] * meter_count)

                    writer.writerow(data_row)
                    f.flush()

                    self.data_count += 1

                    # ── 5. 日志输出 ──
                    execution_time = time.time() - loop_start_time
                    self.root.after(0, lambda et=execution_time:
                        self.poll_time_label.config(
                            text=f"上轮耗时: {et*1000:.0f}ms (目标:{interval}s)"))

                    # 每60次采集输出一次汇总日志
                    if self.data_count - last_progress_log >= 60:
                        last_progress_log = self.data_count
                        online_meters = sum(1 for v in meter_results.values() if v is not None)
                        self.root.after(0, lambda cnt=self.data_count, om=online_meters, et=execution_time:
                            self._log_message(
                                f"采集#{cnt} | 激光器:4路 | 功率计:{om}/{meter_count}在线 | 耗时:{et*1000:.0f}ms",
                                "INFO"))

                    self.root.after(0, self._update_status)

                    # ── 6. 周期睡眠 ──
                    sleep_time = interval - execution_time
                    if sleep_time > 0:
                        while sleep_time > 0 and self.running and not self.stop_event.is_set():
                            time.sleep(min(0.05, sleep_time))
                            sleep_time -= 0.05

            self.root.after(0, lambda: self._log_message("监控任务完成", "SUCCESS"))

        except Exception:
            import traceback
            self.root.after(0, lambda tb=traceback.format_exc():
                self._log_message(f"监控出错: {tb}", "ERROR"))
        finally:
            self.root.after(0, self._on_monitor_stop)

    def _update_status(self):
        if self.start_time:
            paused = 0
            if self.pause_start_time is not None:
                paused = time.time() - self.pause_start_time
            elapsed = int(time.time() - self.start_time - self.total_paused_seconds - paused)
            self.elapsed_label.config(text=f"已运行: {elapsed} 秒")
        self.data_count_label.config(text=f"已采集: {self.data_count} 条数据")

    def _play_alarm_sound(self):
        while self.alarm_running and self.running:
            winsound.Beep(2600, 2000)

    def _continue_monitor(self):
        self._log_message("用户点击继续，恢复监控...", "INFO")
        if self.pause_start_time is not None:
            self.total_paused_seconds += time.time() - self.pause_start_time
            self.pause_start_time = None

        self.warning_active = False
        self.warning_time = None
        self.laser_off_clicked = False
        self.alarm_running = False
        self.pause_event.set()
        self.warning_label.config(text="状态正常", bg="green")
        self.continue_button.config(state=tk.DISABLED)
        self.status_label.config(text="状态: 监控中...", foreground="green")
        self._log_message("报警已解除，监控已恢复", "SUCCESS")

    def _on_closing(self):
        if self.running:
            self._log_message("正在停止监控...", "WARNING")
            self.running = False
            self.stop_event.set()
            self.alarm_running = False
        self._shutdown_devices()
        self.root.destroy()


# ─── 入口 ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    root = tk.Tk()
    app = LaserMeterApp(root)
    root.protocol("WM_DELETE_WINDOW", app._on_closing)
    root.mainloop()
# pyinstaller --onefile --noconsole main2.py
