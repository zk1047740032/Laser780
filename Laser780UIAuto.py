import os
import re
import csv
import time
import tkinter as tk
from tkinter import messagebox, filedialog

try:
    from pywinauto.application import Application
    from pywinauto import timings
    PYW_AVAILABLE = True
except Exception as e:
    PYW_AVAILABLE = False
    print(f"[错误] 导入pywinauto失败: {e}")
    print("请运行: pip install pywinauto")
    exit(1)

# UI自动化
class Laser780_UIAuto:
    """通过UI自动化读取数据"""
    def __init__(self, exe_path, window_title=".*Preci_FECL_AMP_SHG.*", log_func=print):
        self.exe_path = exe_path
        self.window_title = window_title
        self.app = None
        self.win = None
        self.log = log_func

    def start_or_connect(self, timeout=5.0):
        try:
            # 优先连接已运行实例
            self.log("[上位机] 尝试连接已运行实例...")
            self.app = Application(backend="win32").connect(title_re=self.window_title, timeout=2)
            self.win = self.app.window(title_re=self.window_title)
            self.win.set_focus()
            self.log("[上位机] 已连接到运行中的窗口")
        except Exception as e:
            self.log(f"[上位机] 连接失败: {e}")
            self.log("[上位机] 未找到运行实例，尝试启动…")
            self.app = Application(backend="win32").start(cmd_line=f'"{self.exe_path}"')
            self.app.connect(title_re=self.window_title, timeout=timeout)
            self.win = self.app.window(title_re=self.window_title)
            self.win.wait("ready", timeout=timeout)
            self.win.set_focus()
            self.log("[上位机] 已启动并连接")
        return True
    
    # 数据读取
    def Current1_Act(self):
        if self.win is None:
                # 未连接/未获取到窗口句柄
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
                # 未连接/未获取到窗口句柄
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
                # 未连接/未获取到窗口句柄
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
                # 未连接/未获取到窗口句柄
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
                # 未连接/未获取到窗口句柄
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
                # 未连接/未获取到窗口句柄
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
                # 未连接/未获取到窗口句柄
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
                # 未连接/未获取到窗口句柄
                self.log("[上位机] Box Temp读取失败：未连接窗口 (self.win is None)")
                return None
        try:
            label = self.win.child_window(auto_id="labelBoxTemp", class_name="WindowsForms10.STATIC.app.0.141b42a_r7_ad1")
            txt = label.window_text()
            return float(txt)
        except Exception as e:
            self.log(f"[上位机] Box Temp读取失败：{e}")
            return None

def test1():
    print("[测试] 开始运行Laser780UIAuto.py")
    print("[测试] PYW_AVAILABLE =", PYW_AVAILABLE)
    
    try:
        Laser = Laser780_UIAuto(r"D:\Coding\Project\Laser780\host\Preci-Seed.exe")
        print("[测试] 已创建Laser780_UIAuto实例")
        
        print("[测试] 尝试连接或启动上位机...")
        result = Laser.start_or_connect()
        print("[测试] start_or_connect 结果:", result)
        
        print("\n=== 读取数据 ===")
        print("电流1:", Laser.Current1_Act())
        print("电流2:", Laser.Current2_Act())
        print("温度:", Laser.Temperature_Act())
        print("二极管1温度:", Laser.Diode1_Temp())
        print("Power1:", Laser.Power1())
        print("Power2:", Laser.Power2())
        print("Power:", Laser.Power())
        print("箱温度:", Laser.Box_Temp())
    except Exception as e:
        print(f"[测试] 发生异常: {e}")
        import traceback
        traceback.print_exc()

def test2(time1=10):
    """在指定时间内以1Hz采样率读取数据并写入data.csv
    
    Args:
        time1: 采样时间（秒）
    """
    print(f"[测试] 开始运行test2，采样时间：{time1}秒，采样率：1Hz")
    print("[测试] PYW_AVAILABLE =", PYW_AVAILABLE)
    
    try:
        # 创建Laser780_UIAuto实例并连接设备
        Laser = Laser780_UIAuto(r"D:\Coding\Project\Laser780\host\Preci-Seed.exe")
        print("[测试] 已创建Laser780_UIAuto实例")
        
        print("[测试] 尝试连接或启动上位机...")
        result = Laser.start_or_connect()
        print("[测试] start_or_connect 结果:", result)
        
        if not result:
            print("[测试] 连接失败，无法继续")
            return
        
        # 准备CSV文件
        csv_file = "data.csv"
        print(f"[测试] 准备写入数据到：{csv_file}")
        
        # 打开CSV文件并写入表头
        with open(csv_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            # 写入表头
            writer.writerow([
                "时间",
                "电流1",
                "电流2",
                "温度",
                "二极管1温度",
                "Power1",
                "Power2",
                "Power",
                "箱温度"
            ])
        
        # 开始采样
        start_time = time.time()
        end_time = start_time + time1
        sample_count = 0
        
        print(f"[测试] 开始采样，预计采样次数：{time1}次")
        
        while time.time() < end_time:
            # 记录当前时间戳
            timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
            
            # 读取数据
            current1 = Laser.Current1_Act()
            current2 = Laser.Current2_Act()
            temperature = Laser.Temperature_Act()
            diode1_temp = Laser.Diode1_Temp()
            power1 = Laser.Power1()
            power2 = Laser.Power2()
            power = Laser.Power()
            box_temp = Laser.Box_Temp()
            
            # 构建数据行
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
            
            # 写入CSV文件
            with open(csv_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow(data_row)
            
            # 打印采样信息
            sample_count += 1
            print(f"[测试] 采样 {sample_count}: {timestamp} - 电流1: {current1}, 电流2: {current2}, 温度: {temperature}")
            
            # 等待1秒（实现1Hz采样率）
            time.sleep(1)
        
        print(f"[测试] 采样完成，共采集 {sample_count} 个样本")
        print(f"[测试] 数据已保存到：{csv_file}")
        
    except Exception as e:
        print(f"[测试] 发生异常: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    test2()