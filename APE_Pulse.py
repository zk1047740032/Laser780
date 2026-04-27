import re
import os
import time
import csv
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import pytesseract
from pywinauto import Desktop
from PIL import ImageOps, Image
from datetime import datetime

pytesseract.pytesseract.tesseract_cmd = r'D:\Program Files\Tesseract-OCR\tesseract.exe'

def extract_pulselink_data(app_win):
    try:
        if app_win.is_minimized():
            app_win.restore()
            app_win.set_focus()

        full_image = app_win.capture_as_image()

        # 1. 稍微放宽裁剪区域，防止长数字被物理截断
        # 建议把原来的 right 1160 增加到 1200，bottom 增加到 490
        left, top, right, bottom = 165, 200, 730, 290
        crop_box = (left, top, right, bottom)
        cropped_image = full_image.crop(crop_box)

        # 2. 图像放大 (Upscaling) 
        new_size = (cropped_image.width * 2, cropped_image.height * 2)
        resized_image = cropped_image.resize(new_size, Image.Resampling.LANCZOS)

        # 3. 灰度化与二值化 (Binarization)
        gray_image = ImageOps.grayscale(resized_image)
        # 阈值设定：像素值 > 150 变白(255)，否则变黑(0)。这个值可根据实际情况微调
        bw_image = gray_image.point(lambda x: 0 if x < 150 else 255, '1')

        # 4. 增加安全白边 (Padding) - 极其关键！
        # 给图片四周增加 30 像素的纯白边框，防止 Tesseract 吞掉边缘的字符
        padded_image = ImageOps.expand(bw_image, border=30, fill='white')

        # 【调试建议】：如果你想看看处理后的图片到底有多清晰，可以取消下面这行的注释
        # padded_image.save("debug_ocr_ready.png")

        # 5. 执行 OCR
        custom_config = r'--psm 6 -c tessedit_char_whitelist=0123456789.ACFPulsefitGausionMSEps:-E'
        raw_text = pytesseract.image_to_string(padded_image, config=custom_config)

        acf_val, fit_val = None, None

        acf_match = re.search(r'ACF:\s*([0-9.]+)', raw_text)
        if acf_match:
            acf_val = float(acf_match.group(1))

        fit_match = re.search(r'fit.*:\s*([0-9.]+)', raw_text)
        if fit_match:
            fit_val = float(fit_match.group(1))

        return acf_val, fit_val

    except Exception as e:
        print(f"提取异常: {e}")
        return None, None


class APEPulseApp:
    def __init__(self, root):
        self.root = root
        self.root.title("APE Pulse 数据采集程序")
        self.root.geometry("900x600")

        self.running = False
        self.collection_thread = None
        self.stop_event = threading.Event()
        self.data_count = 0
        self.start_time = None

        self._setup_ui()

    def _setup_ui(self):
        main_paned = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_paned.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        left_frame = ttk.Frame(main_paned, width=400)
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
        self.file_path_var = tk.StringVar(value=os.path.join(os.getcwd(), f"ape_pulse_data_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"))
        ttk.Entry(file_input_frame, textvariable=self.file_path_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(file_input_frame, text="浏览", command=self._browse_file).pack(side=tk.LEFT)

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

        self.start_button = ttk.Button(button_frame, text="开始采集", command=self._start_collection, style="Start.TButton")
        self.start_button.pack(side=tk.LEFT, padx=5)
        self.stop_button = ttk.Button(button_frame, text="停止采集", command=self._stop_collection, state=tk.DISABLED, style="Stop.TButton")
        self.stop_button.pack(side=tk.LEFT, padx=5)

        style = ttk.Style()
        style.configure("Start.TButton", background="green", foreground="black")
        style.configure("Stop.TButton", background="red", foreground="black")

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

        self.log_text = tk.Text(log_frame, wrap=tk.WORD, width=50, height=30)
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
        file_path = self.file_path_var.get()
        if not file_path:
            messagebox.showerror("错误", "请选择保存文件路径")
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
        self.status_label.config(text=f"状态: 采集中...", foreground="green")

        self.collection_thread = threading.Thread(target=self._collection_worker, args=(file_path, runtime_hours * 3600, interval_seconds))
        self.collection_thread.daemon = True
        self.collection_thread.start()

    def _collection_worker(self, file_path, runtime_seconds, interval):
        try:
            # --- 优化点 1：在循环外部，只查找一次窗口 ---
            self.root.after(0, lambda: self._log_message("正在定位 APE pulseLink 窗口...", "INFO"))
            windows = Desktop(backend="uia").windows(title_re=".*APE pulseLink.*")
            if not windows:
                self.root.after(0, lambda: self._log_message("启动失败：未找到目标窗口", "ERROR"))
                return
            
            app_win = windows[0]
            self.root.after(0, lambda: self._log_message("窗口定位成功，开始采集", "SUCCESS"))
            # ----------------------------------------------

            with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow(["Timestamp", "ACF (ps)", "Pulse Fit (ps)"])

                start_time = time.time()
                
                while self.running and (time.time() - start_time) < runtime_seconds:
                    if self.stop_event.is_set():
                        break

                    # 记录单次循环的开始时间
                    loop_start_time = time.time()

                    # 传入缓存的窗口对象
                    acf, pulse_fit = extract_pulselink_data(app_win)
                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                    if acf is not None and pulse_fit is not None:
                        writer.writerow([timestamp, acf, pulse_fit])
                        f.flush()
                        self.data_count += 1
                        self.root.after(0, lambda a=acf, p=pulse_fit: self._log_message(f"采集数据 -> ACF: {a} ps, Fit: {p} ps", "SUCCESS"))
                    else:
                        self.root.after(0, lambda: self._log_message("未检测到数据，跳过本次采集", "WARNING"))

                    self.root.after(0, self._update_status)

                    # --- 优化点 2：动态补偿睡眠时间 ---
                    # 计算刚才截图和OCR花费了多少时间
                    execution_time = time.time() - loop_start_time
                    # 应该睡眠的时间 = 设定的间隔 - 执行花费的时间
                    sleep_time = interval - execution_time
                    
                    # 只有当执行时间小于设定间隔时，才需要睡眠
                    if sleep_time > 0:
                        while sleep_time > 0 and self.running and not self.stop_event.is_set():
                            time.sleep(min(0.1, sleep_time)) # 每次最多睡0.1秒，保证能迅速响应停止按钮
                            sleep_time -= 0.1
                    # ----------------------------------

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
    app = APEPulseApp(root)
    root.protocol("WM_DELETE_WINDOW", app._on_closing)
    root.mainloop()
# pyinstaller --onefile --noconsole APE_Pulse.py
# pyinstaller --onefile --noconsole --hidden-import=pytesseract --hidden-import=tkinter "D:\coding\project\APE_Pulse\APE_Pulse.py"