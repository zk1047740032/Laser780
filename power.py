import time
from pywinauto.application import Application
from pywinauto import timings

# --- 优化点 1：调整或关闭 pywinauto 的全局隐式延迟 ---
# 这些默认值主要用于增强点击/输入等操作的稳定性，纯读取可以设为0
timings.Timings.window_find_timeout = 0
timings.Timings.exists_timeout = 0
timings.Timings.after_click_wait = 0 

# 连接程序与定位控件 (假设定位代码不变)
app = Application(backend="uia").connect(path=r"D:\Program Files (x86)\LBTEK\OpticalPowerMeter\OpticalPowerMeter.exe") 
main_dlg = app.top_window()
# 确保在循环外完成所有查找动作，只保留具体的元素对象
data_item = main_dlg.child_window(control_type="DataItem", found_index=1).wrapper_object()

print("开始高速读取...")

while True:
    try:
        # --- 优化点 2：直接访问底层属性，跳过 window_text() 的冗余检查 ---
        current_value = data_item.element_info.name
        
        # print() 操作在控制台输出本身也会带来几十毫秒的 I/O 延迟
        # 如果需要极速处理，建议将数据存入队列或只在发生变化时打印
        print(f"当前获取的数值: {current_value}")
        
        # --- 优化点 3：降低休眠时间 ---
        # 0.01秒 = 10ms，相当于最高 100次/秒 的读取频率。可根据 CPU 承受能力微调。
        time.sleep(1) 

    except Exception as e:
        print(f"读取中断: {e}")
        break