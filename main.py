import os
import re
import csv
import time
import tkinter as tk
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


class Laser780_UIAuto:
    def __init__(self, exe_path, window_title=".*Preci_FECL_AMP_SHG.*", log_func=print):
        self.exe_path = exe_path
        self.window_title = window_title
        self.app = None
        self.win = None
        self.log = log_func

    def start_or_connect(self, timeout=5.0):
        try:
            self.log("[上位机] 尝试连接已运行实例...")
            self.app = Application(backend="win32").connect(title_re=self.window_title, timeout=2)
            self.win = self.app.window(title_re=self.window_title)
            self.win.set_focus()
            self.log("[上位机] 已连接到运行中的窗口")
        except Exception as e:
            self.log(f"[上位机] 连接失败: {e}")
            self.log("[上位机] 未找到运行实例，尝试启动...")
            self.app = Application(backend="win32").start(cmd_line=f'"{self.exe_path}"')
            self.app.connect(title_re=self.window_title, timeout=timeout)
            self.win = self.app.window(title_re=self.window_title)
            self.win.wait("ready", timeout=timeout)
            self.win.set_focus()
            self.log("[上位机] 已启动并连接")
        return True

    def Current1_Act(self):
        if self.win is None:
            self.log("[上位机] 电流1读取失败：未连接窗口 (self.win is None)")
            return None
        try:
            label = self.win.child_window(auto_id="Label_current", class_name="WindowsForms10.STATIC.app.0.141b42a_r7_ad1")
            txt = label.window_text()
            return float(txt)
        except Exception as e:
            self.log(f"[上位机] 电流1读取失败：{e}")
            return None

    def Current2_Act(self):
        if self.win is None:
            self.log("[上位机] 电流2读取失败：未连接窗口 (self.win is None)")
            return None
        try:
            label = self.win.child_window(auto_id="label_current2", class_name="WindowsForms10.STATIC.app.0.141b42a_r7_ad1")
            txt = label.window_text()
            return float(txt)
        except Exception as e:
            self.log(f"[上位机] 电流2读取失败：{e}")
            return None

    def Temperature_Act(self):
        if self.win is None:
            self.log("[上位机] Temperature_Act读取失败：未连接窗口 (self.win is None)")
            return None
        try:
            label = self.win.child_window(auto_id="Label_Temperature", class_name="WindowsForms10.STATIC.app.0.141b42a_r7_ad1")
            txt = label.window_text()
            return float(txt)
        except Exception as e:
            self.log(f"[上位机] Temperature_Act读取失败：{e}")
            return None

    def Diode1_Temp(self):
        if self.win is None:
            self.log("[上位机] Diode1_Temp读取失败：未连接窗口 (self.win is None)")
            return None
        try:
            label = self.win.child_window(auto_id="label_DiodeTemp", class_name="WindowsForms10.STATIC.app.0.141b42a_r7_ad1")
            txt = label.window_text()
            return float(txt)
        except Exception as e:
            self.log(f"[上位机] Diode1_Temp读取失败：{e}")
            return None

    def Power1(self):
        if self.win is None:
            self.log("[上位机] Power1读取失败：未连接窗口 (self.win is None)")
            return None
        try:
            label = self.win.child_window(auto_id="label_Wavelength", class_name="WindowsForms10.STATIC.app.0.141b42a_r7_ad1")
            txt = label.window_text()
            return float(txt)
        except Exception as e:
            self.log(f"[上位机] Power1读取失败：{e}")
            return None

    def Power2(self):
        if self.win is None:
            self.log("[上位机] Power2读取失败：未连接窗口 (self.win is None)")
            return None
        try:
            label = self.win.child_window(auto_id="label_HV", class_name="WindowsForms10.STATIC.app.0.141b42a_r7_ad1")
            txt = label.window_text()
            return float(txt)
        except Exception as e:
            self.log(f"[上位机] Power2读取失败：{e}")
            return None

    def Power(self):
        if self.win is None:
            self.log("[上位机] Power读取失败：未连接窗口 (self.win is None)")
            return None
        try:
            label = self.win.child_window(auto_id="label_Power", class_name="WindowsForms10.STATIC.app.0.141b42a_r7_ad1")
            txt = label.window_text()
            return float(txt)
        except Exception as e:
            self.log(f"[上位机] Power读取失败：{e}")
            return None

    def Box_Temp(self):
        if self.win is None:
            self.log("[上位机] Box Temp读取失败：未连接窗口 (self.win is None)")
            return None
        try:
            label = self.win.child_window(auto_id="labelBoxTemp", class_name="WindowsForms10.STATIC.app.0.141b42a_r7_ad1")
            txt = label.window_text()
            return float(txt)
        except Exception as e:
            self.log(f"[上位机] Box Temp读取失败：{e}")
            return None


class PowerReader:
    def __init__(self, exe_path, log_func=print):
        self.exe_path = exe_path
        self.log = log_func
        self.app = None
        self.data_item = None
        timings.Timings.window_find_timeout = 0
        timings.Timings.exists_timeout = 0
        timings.Timings.after_click_wait = 0

    def connect(self):
        try:
            self.log("[功率计] 尝试连接功率计...")
            self.app = Application(backend="uia").connect(path=self.exe_path)
            main_dlg = self.app.top_window()
            self.data_item = main_dlg.child_window(control_type="DataItem", found_index=1).wrapper_object()
            self.log("[功率计] 功率计连接成功")
            return True
        except Exception as e:
            self.log(f"[功率计] 连接失败: {e}")
            return False

    def read_power(self):
        if self.data_item is None:
            return None
        try:
            return self.data_item.element_info.name
        except Exception as e:
            self.log(f"[功率计] 读取失败: {e}")
            return None


class LaserMeterApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Laser780 综合数据采集程序")
        self.root.geometry("1000x650")

        self.running = False
        self.collection_thread = None
        self.stop_event = Event()
        self.data_count = 0
        self.start_time = None

        self.laser = None
        self.power_reader = None

        self._setup_ui()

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
        title_label = ttk.Label(parent, text="控制面板", font=("Microsoft YaHei", 14, "bold"))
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

        settings_frame = ttk.LabelFrame(parent, text="采集参数", padding=10)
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

        button_frame = ttk.Frame(parent)
        button_frame.pack(pady=20)

        self.start_button = ttk.Button(button_frame, text="开始采集", command=self._start_collection)
        self.start_button.pack(side=tk.LEFT, padx=5)
        self.stop_button = ttk.Button(button_frame, text="停止采集", command=self._stop_collection, state=tk.DISABLED)
        self.stop_button.pack(side=tk.LEFT, padx=5)

        status_frame = ttk.LabelFrame(parent, text="状态信息", padding=10)
        status_frame.pack(fill=tk.BOTH, expand=True)

        self.status_label = ttk.Label(status_frame, text="状态: 空闲", foreground="gray")
        self.status_label.pack(anchor=tk.W)

        self.data_count_label = ttk.Label(status_frame, text="已采集: 0 条数据")
        self.data_count_label.pack(anchor=tk.W, pady=(5, 0))

        self.elapsed_label = ttk.Label(status_frame, text="已运行: 0 秒")
        self.elapsed_label.pack(anchor=tk.W, pady=(5, 0))

    def _setup_right_panel(self, parent):
        title_label = ttk.Label(parent, text="日志区域", font=("Microsoft YaHei", 14, "bold"))
        title_label.pack(pady=(0, 10))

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
        self._log_message("请设置参数后点击开始采集", "INFO")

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

    def _start_collection(self):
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

        self.power_reader = PowerReader(
            exe_path=self.power_path_var.get(),
            log_func=self._log_message
        )

        if not self.power_reader.connect():
            self._log_message("功率计连接失败", "ERROR")
            return

        runtime_hours = self.runtime_var.get()
        interval_seconds = self.interval_var.get()

        self._log_message(f"开始采集任务 (运行时长: {runtime_hours}h, 间隔: {interval_seconds}s)", "SUCCESS")
        self._log_message(f"数据将保存至: {file_path}", "INFO")

        self.running = True
        self.stop_event.clear()
        self.data_count = 0
        self.start_time = time.time()
        self.start_button.config(state=tk.DISABLED)
        self.stop_button.config(state=tk.NORMAL)
        self.status_label.config(text="状态: 采集中...", foreground="green")

        self.collection_thread = Thread(target=self._collection_worker, args=(file_path, runtime_hours * 3600, interval_seconds))
        self.collection_thread.daemon = True
        self.collection_thread.start()

    def _collection_worker(self, file_path, runtime_seconds, interval):
        try:
            with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow([
                    "时间",
                    "电流1",
                    "电流2",
                    "温度",
                    "二极管1温度",
                    "Power1",
                    "Power2",
                    "Power",
                    "箱温度",
                    "光学功率"
                ])

                start_time = time.time()

                while self.running and (time.time() - start_time) < runtime_seconds:
                    if self.stop_event.is_set():
                        break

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
                    optical_power = self.power_reader.read_power()

                    data_row = [
                        timestamp,
                        current1,
                        current2,
                        temperature,
                        diode1_temp,
                        power1,
                        power2,
                        power,
                        box_temp,
                        optical_power
                    ]

                    writer.writerow(data_row)
                    f.flush()

                    self.data_count += 1
                    self.root.after(0, lambda c1=current1, c2=current2, t=temperature, p=optical_power:
                        self._log_message(f"采集 -> 电流1: {c1}, 电流2: {c2}, 温度: {t}, 功率: {p}", "SUCCESS"))

                    self.root.after(0, self._update_status)

                    execution_time = time.time() - loop_start_time
                    sleep_time = interval - execution_time

                    if sleep_time > 0:
                        while sleep_time > 0 and self.running and not self.stop_event.is_set():
                            time.sleep(min(0.1, sleep_time))
                            sleep_time -= 0.1

            self.root.after(0, lambda: self._log_message("采集任务完成", "SUCCESS"))

        except Exception as e:
            self.root.after(0, lambda: self._log_message(f"采集出错: {str(e)}", "ERROR"))
        finally:
            self.root.after(0, self._on_collection_stop)

    def _update_status(self):
        if self.start_time:
            elapsed = int(time.time() - self.start_time)
            self.elapsed_label.config(text=f"已运行: {elapsed} 秒")
        self.data_count_label.config(text=f"已采集: {self.data_count} 条数据")

    def _stop_collection(self):
        self._log_message("正在停止采集...", "WARNING")
        self.stop_event.set()
        self.running = False

    def _on_collection_stop(self):
        self.running = False
        self.start_button.config(state=tk.NORMAL)
        self.stop_button.config(state=tk.DISABLED)
        self.status_label.config(text="状态: 已停止", foreground="red")
        self._log_message("采集已停止", "SYSTEM")

    def _on_closing(self):
        if self.running:
            self._log_message("正在停止采集...", "WARNING")
            self.running = False
            self.stop_event.set()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = LaserMeterApp(root)
    root.protocol("WM_DELETE_WINDOW", app._on_closing)
    root.mainloop()