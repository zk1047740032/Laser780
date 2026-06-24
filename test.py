import os
import csv
import json
import sys
import time
import tkinter as tk
import winsound
from tkinter import ttk, filedialog, messagebox
from datetime import datetime
from threading import Thread, Event

try:
    from pywinauto.application import Application
    from pywinauto import timings
    PYW_AVAILABLE = True
except Exception as e:
    PYW_AVAILABLE = False
    print(f"[错误] 导入pywinauto失败: {e}")
    print("请运行: pip install pywinauto")

try:
    from pywinauto import Desktop
    DESKTOP_AVAILABLE = True
except Exception as e:
    DESKTOP_AVAILABLE = False
    print(f"[错误] 导入Desktop失败: {e}")


class Laser780:
    """通过780通讯协议直接读取数据"""
    HEAD = 0x50
    TAIL = (0x0D, 0x0A)
    
    def __init__(self, port='COM1', baudrate=115200, log_func=print):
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

    def laser_off(self):
        try:
            pass
        except Exception as e:
            pass
            return False

class PowerReader:
    def __init__(self, exe_path, meter_count=1, log_func=print):
        self.exe_path = exe_path
        self.meter_count = meter_count
        self.log = log_func
        self.app = None
        self.table_control = None
        timings.Timings.window_find_timeout = 0
        timings.Timings.exists_timeout = 0
        timings.Timings.after_click_wait = 0

    def connect(self):
        try:
            self.log(f"[功率计] 尝试连接功率计 (共{self.meter_count}个)...")
            self.app = Application(backend="uia").connect(path=self.exe_path)
            main_dlg = self.app.top_window()
            table_id = "MainWidget.stackedWidget.pageMeasure.wgData.wgPowerTable.tableWidgetPower"
            self.table_control = main_dlg.child_window(auto_id=table_id).wrapper_object()
            self.log(f"[功率计] 成功连接")
            return True
        except Exception as e:
            self.log(f"[功率计] 连接失败: {e}")
            return False

    def read_power(self):
        if not self.table_control:
            return [None] * self.meter_count
        children = self.table_control.children()
        results = []
        i = 4
        while i + 2 < len(children) and len(results) < self.meter_count:
            val = children[i + 1].window_text()
            try:
                results.append(float(val))
            except:
                results.append(None)
            i += 3
        while len(results) < self.meter_count:
            results.append(None)
        return results


class LaserMeterApp:
    if getattr(sys, 'frozen', False):
        CONFIG_PATH = os.path.join(os.path.dirname(sys.executable), "config.json")
    else:
        CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

    def __init__(self, root):
        self.root = root
        self.root.title("光纤-裸板780老化监控")
        self.root.geometry("1090x1230")

        self.running = False
        self.collection_thread = None
        self.stop_event = Event()
        self.data_count = 0
        self.start_time = None

        self.laser = None
        self.power_reader = None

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

    def _setup_ui(self):
        main_paned = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_paned.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        left_frame = ttk.Frame(main_paned, width=450)
        main_paned.add(left_frame, weight=0)

        right_frame = ttk.Frame(main_paned)
        main_paned.add(right_frame, weight=1)

        self._setup_left_panel(left_frame)
        self._setup_right_panel(right_frame)

    def _setup_left_panel(self, parent):
        title_label = ttk.Label(parent, text="参数设置", font=("Microsoft YaHei", 14, "bold"))
        title_label.pack(pady=(0, 20))

        file_frame = ttk.LabelFrame(parent, text="文件设置", padding=10)
        file_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(file_frame, text="保存路径:").pack(anchor=tk.W)
        file_input_frame = ttk.Frame(file_frame)
        file_input_frame.pack(fill=tk.X, pady=(5, 0))
        self.file_path_var = tk.StringVar(value=os.path.join(os.getcwd(), f"laser_power_data_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"))
        ttk.Entry(file_input_frame, textvariable=self.file_path_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(file_input_frame, text="浏览", command=self._browse_file).pack(side=tk.LEFT)

        laser_frame = ttk.LabelFrame(parent, text="上位机设置", padding=10)
        laser_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(laser_frame, text="软件路径:").pack(anchor=tk.W)
        laser_path_frame = ttk.Frame(laser_frame)
        laser_path_frame.pack(fill=tk.X, pady=(5, 0))
        self.laser_path_var = tk.StringVar(value=r"D:\Coding\Project\Laser780\host\Preci-Seed.exe")
        ttk.Entry(laser_path_frame, textvariable=self.laser_path_var).pack(side=tk.LEFT, fill=tk.X, expand=True)

        ttk.Label(laser_frame, text="窗口标题(正则):").pack(anchor=tk.W, pady=(5, 0))
        self.laser_title_var = tk.StringVar(value=".*Preci_FECL_AMP_SHG.*")
        ttk.Entry(laser_frame, textvariable=self.laser_title_var).pack(fill=tk.X, pady=(5, 0))

        power_frame = ttk.LabelFrame(parent, text="功率计设置", padding=10)
        power_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(power_frame, text="软件路径:").pack(anchor=tk.W)
        power_path_frame = ttk.Frame(power_frame)
        power_path_frame.pack(fill=tk.X, pady=(5, 0))
        self.power_path_var = tk.StringVar(value=r"D:\Program Files (x86)\LBTEK\OpticalPowerMeter\OpticalPowerMeter.exe")
        ttk.Entry(power_path_frame, textvariable=self.power_path_var).pack(side=tk.LEFT, fill=tk.X, expand=True)

        meter_count_frame = ttk.Frame(power_frame)
        meter_count_frame.pack(fill=tk.X, pady=(5, 0))
        ttk.Label(meter_count_frame, text="功率计数量:").pack(side=tk.LEFT)
        self.meter_count_var = tk.IntVar(value=1)
        meter_count_spin = ttk.Spinbox(meter_count_frame, from_=1, to=8, textvariable=self.meter_count_var, width=5)
        meter_count_spin.pack(side=tk.RIGHT)
        ttk.Label(meter_count_frame, text="(1-8)").pack(side=tk.RIGHT, padx=(0, 5))

        settings_frame = ttk.LabelFrame(parent, text="监控参数", padding=10)
        settings_frame.pack(fill=tk.X, pady=(0, 10))

        runtime_frame = ttk.Frame(settings_frame)
        runtime_frame.pack(fill=tk.X, pady=(0, 5))
        ttk.Label(runtime_frame, text="运行时间 (小时):").pack(side=tk.LEFT)
        self.runtime_var = tk.IntVar(value=24)
        runtime_spin = ttk.Spinbox(runtime_frame, from_=1, to=168, textvariable=self.runtime_var, width=10)
        runtime_spin.pack(side=tk.RIGHT)

        interval_frame = ttk.Frame(settings_frame)
        interval_frame.pack(fill=tk.X)
        ttk.Label(interval_frame, text="采集间隔 (秒):").pack(side=tk.LEFT)
        self.interval_var = tk.IntVar(value=1)
        interval_spin = ttk.Spinbox(interval_frame, from_=1, to=60, textvariable=self.interval_var, width=10)
        interval_spin.pack(side=tk.RIGHT)

        warning_frame = ttk.LabelFrame(parent, text="预警设置", padding=10)
        warning_frame.pack(fill=tk.X, pady=(0, 10))

        warning_status_frame = ttk.Frame(warning_frame)
        warning_status_frame.pack(fill=tk.X)
        ttk.Label(warning_status_frame, text="预警状态:").pack(side=tk.LEFT)
        self.warning_label = tk.Label(warning_status_frame, text="状态正常", bg="green", fg="white", width=15, relief=tk.SUNKEN)
        self.warning_label.pack(side=tk.LEFT, padx=(5, 0))

        warning_delay_frame = ttk.Frame(warning_frame)
        warning_delay_frame.pack(fill=tk.X, pady=(5, 0))
        ttk.Label(warning_delay_frame, text="预警延迟关闭 (分钟):").pack(side=tk.LEFT)
        self.warning_delay_var = tk.IntVar(value=10)
        warning_delay_spin = ttk.Spinbox(warning_delay_frame, from_=1, to=60, textvariable=self.warning_delay_var, width=5)
        warning_delay_spin.pack(side=tk.RIGHT)

        alarm_threshold_frame = ttk.Frame(warning_frame)
        alarm_threshold_frame.pack(fill=tk.X, pady=(5, 0))
        ttk.Label(alarm_threshold_frame, text="报警阈值 (mW):").pack(side=tk.LEFT)
        self.alarm_threshold_var = tk.DoubleVar(value=0.1)
        alarm_threshold_spin = ttk.Spinbox(alarm_threshold_frame, from_=0.01, to=10.0, increment=0.01, textvariable=self.alarm_threshold_var, width=10)
        alarm_threshold_spin.pack(side=tk.RIGHT)

        button_frame = ttk.Frame(parent)
        button_frame.pack(pady=20)

        self.start_button = ttk.Button(button_frame, text="开始监控", command=self._start_monitor, width=8)
        self.start_button.pack(side=tk.LEFT, padx=2)
        self.continue_button = ttk.Button(button_frame, text="继续", command=self._continue_monitor, state=tk.DISABLED, width=8)
        self.continue_button.pack(side=tk.LEFT, padx=2)
        self.stop_button = ttk.Button(button_frame, text="停止监控", command=self._stop_monitor, state=tk.DISABLED, width=8)
        self.stop_button.pack(side=tk.LEFT, padx=2)
        self.save_button = ttk.Button(button_frame, text="保存参数", command=self._save_config, width=8)
        self.save_button.pack(side=tk.LEFT, padx=2)

        status_frame = ttk.LabelFrame(parent, text="状态信息", padding=10)
        status_frame.pack(fill=tk.BOTH, expand=True)

        self.status_label = ttk.Label(status_frame, text="状态: 空闲", foreground="gray")
        self.status_label.pack(anchor=tk.W)

        self.data_count_label = ttk.Label(status_frame, text="已采集: 0 条数据")
        self.data_count_label.pack(anchor=tk.W, pady=(5, 0))

        self.elapsed_label = ttk.Label(status_frame, text="已运行: 0 秒")
        self.elapsed_label.pack(anchor=tk.W, pady=(5, 0))

    def _setup_right_panel(self, parent):
        # title_label = ttk.Label(parent, text="日志区域", font=("Microsoft YaHei", 14, "bold"))
        # title_label.pack(pady=(0, 10))

        log_frame = ttk.Frame(parent)
        log_frame.pack(fill=tk.BOTH, expand=True)

        self.log_text = tk.Text(log_frame, wrap=tk.WORD, width=60, height=35)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        scrollbar = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text.config(yscrollcommand=scrollbar.set)

        self.log_text.tag_config("INFO", foreground="black")
        self.log_text.tag_config("WARNING", foreground="orange")
        self.log_text.tag_config("ERROR", foreground="red")
        self.log_text.tag_config("SUCCESS", foreground="green")
        self.log_text.tag_config("SYSTEM", foreground="blue")

        self._log_message("程序已初始化", "SYSTEM")
        self._log_message("请设置参数后点击开始监控", "INFO")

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

    def _save_config(self):
        config = {
            "laser_path": self.laser_path_var.get(),
            "laser_title": self.laser_title_var.get(),
            "power_path": self.power_path_var.get(),
            "meter_count": self.meter_count_var.get(),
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
            if "laser_path" in config:
                self.laser_path_var.set(config["laser_path"])
            if "laser_title" in config:
                self.laser_title_var.set(config["laser_title"])
            if "power_path" in config:
                self.power_path_var.set(config["power_path"])
            if "meter_count" in config:
                self.meter_count_var.set(config["meter_count"])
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

    def _start_monitor(self):
        if not PYW_AVAILABLE:
            messagebox.showerror("错误", "pywinauto未正确安装，无法继续")
            return

        file_path = self.file_path_var.get()
        if not file_path:
            messagebox.showerror("错误", "请选择保存文件路径")
            return

        self._log_message("正在初始化设备连接...", "INFO")

        self.laser = Laser780_UIAuto(
            exe_path=self.laser_path_var.get(),
            window_title=self.laser_title_var.get(),
            log_func=self._log_message
        )

        if not self.laser.start_or_connect():
            self._log_message("上位机连接失败", "ERROR")
            return

        meter_count = self.meter_count_var.get()

        self.power_reader = PowerReader(
            exe_path=self.power_path_var.get(),
            meter_count=meter_count,
            log_func=self._log_message
        )

        if not self.power_reader.connect():
            self._log_message("功率计连接失败", "ERROR")
            return

        runtime_hours = self.runtime_var.get()
        interval_seconds = self.interval_var.get()

        self._log_message(f"开始监控任务 (运行时长: {runtime_hours}h, 间隔: {interval_seconds}s, 功率计: {meter_count}个)", "SUCCESS")
        self._log_message(f"数据将保存至: {file_path}", "INFO")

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

        self.collection_thread = Thread(target=self._monitor_worker, args=(file_path, runtime_hours * 3600, interval_seconds, meter_count))
        self.collection_thread.daemon = True
        self.collection_thread.start()

    def _monitor_worker(self, file_path, runtime_seconds, interval, meter_count):
        try:
            with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                csv_header = [
                    "时间",
                    "电流1",
                    "电流2",
                    "温度",
                    "二极管1温度",
                    "Power1",
                    "Power2",
                    "Power",
                    "箱温度"
                ]
                for i in range(1, meter_count + 1):
                    csv_header.append(f"光学功率{i}")
                writer.writerow(csv_header)

                worker_start = time.time()
                worker_paused_total = 0.0

                while self.running:
                    effective_elapsed = time.time() - worker_start - worker_paused_total
                    if effective_elapsed >= runtime_seconds:
                        break

                    if self.stop_event.is_set():
                        break

                    if self.warning_active and not self.laser_off_clicked:
                        elapsed_since_warning = time.time() - self.warning_time
                        remaining_seconds = self.warning_delay_minutes * 60 - elapsed_since_warning
                        if remaining_seconds <= 0:
                            self.root.after(0, lambda:
                                self._log_message(f"延迟时间已到，正在关闭激光器...", "ERROR"))
                            if self.laser.laser_off():
                                self.laser_off_clicked = True
                                self.alarm_running = False
                                self.root.after(0, lambda:
                                    self.warning_label.config(text="已关闭激光器", bg="red"))
                                self.root.after(0, lambda:
                                    self._log_message("激光器已关闭", "ERROR"))
                            else:
                                self.root.after(0, lambda:
                                    self._log_message("激光器关闭失败", "ERROR"))
                        else:
                            self.root.after(0, lambda rem=int(remaining_seconds):
                                self.warning_label.config(text=f"等待关闭({rem}秒)", bg="orange"))

                    if not self.pause_event.is_set():
                        pause_begin = time.time()
                        self.pause_event.wait(timeout=1.0)
                        worker_paused_total += time.time() - pause_begin
                        if not self.running or self.stop_event.is_set():
                            break
                        continue

                    loop_start_time = time.time()

                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                    current1 = self.laser.Current1_Act()
                    current2 = self.laser.Current2_Act()
                    temperature = self.laser.Temperature_Act()
                    diode1_temp = self.laser.Diode1_Temp()
                    power1 = self.laser.Power1()
                    power2 = self.laser.Power2()
                    power = self.laser.Power()
                    box_temp = self.laser.Box_Temp()
                    optical_powers = self.power_reader.read_power()

                    low_power_indices = []
                    for i, p in enumerate(optical_powers):
                        if p is None or (isinstance(p, (int, float)) and p < self.alarm_threshold):
                            low_power_indices.append(i + 1)

                    if low_power_indices and not self.warning_active:
                        self.warning_active = True
                        self.pause_event.clear()
                        self.pause_start_time = time.time()
                        self.warning_time = time.time()
                        low_str = ", ".join([f"P{i}" for i in low_power_indices])
                        self.root.after(0, lambda lows=low_str:
                            self._log_message(f"预警！检测到以下功率低于阈值({self.alarm_threshold}mW): {lows}", "ERROR"))
                        self.root.after(0, lambda:
                            self.warning_label.config(text="功率异常！等待关闭...", bg="red"))
                        self.root.after(0, lambda:
                            self.continue_button.config(state=tk.NORMAL))
                        if self.alarm_thread is None:
                            self.alarm_running = True
                            self.alarm_thread = Thread(target=self._play_alarm_sound, daemon=True)
                            self.alarm_thread.start()

                    data_row = [
                        timestamp,
                        current1,
                        current2,
                        temperature,
                        diode1_temp,
                        power1,
                        power2,
                        power,
                        box_temp
                    ]
                    data_row.extend(optical_powers)

                    writer.writerow(data_row)
                    f.flush()

                    self.data_count += 1
                    power_str = ", ".join([f"P{i+1}:{p}" for i, p in enumerate(optical_powers) if p is not None])
                    self.root.after(0, lambda c1=current1, c2=current2, t=temperature, ps=power_str:
                        self._log_message(f"采集 -> 电流1: {c1}, 电流2: {c2}, 温度: {t}, {ps}", "SUCCESS"))

                    self.root.after(0, self._update_status)

                    execution_time = time.time() - loop_start_time
                    sleep_time = interval - execution_time

                    if sleep_time > 0:
                        while sleep_time > 0 and self.running and not self.stop_event.is_set():
                            time.sleep(min(0.1, sleep_time))
                            sleep_time -= 0.1

            self.root.after(0, lambda: self._log_message("监控任务完成", "SUCCESS"))

        except Exception as e:
            self.root.after(0, lambda: self._log_message(f"监控出错: {str(e)}", "ERROR"))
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
            #winsound.Beep(1800, 300)

    def _continue_monitor(self):
        """继续按钮回调：清空报警状态，恢复数据采集和计时"""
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

    def _on_closing(self):
        if self.running:
            self._log_message("正在停止监控...", "WARNING")
            self.running = False
            self.stop_event.set()
            self.alarm_running = False
        self.root.destroy()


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
# pyinstaller --onefile --noconsole main.py