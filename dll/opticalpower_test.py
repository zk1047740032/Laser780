import ctypes
from ctypes import c_int, c_double, c_ushort, c_char, c_longlong, POINTER, byref, create_string_buffer
import time
from time import sleep

# DLL 路径 - 替换为您电脑里面的 dll 的绝对路径或者相对路径
dll_path = r"./dll/OpticalPowerLibrary.dll"
print(f"dll_path: {dll_path}")
power_dll = ctypes.CDLL(dll_path)

# 定义 PowerData 结构体
class PowerData(ctypes.Structure):
    _fields_ = [
        ("msecs", c_longlong),
        ("power", c_double)
    ]

# 设置必要的函数原型
power_dll.scanDev.argtypes = [POINTER(c_int), c_int]
power_dll.scanDev.restype = c_int

power_dll.openDev.argtypes = [c_int]
power_dll.openDev.restype = c_int

power_dll.closeDev.argtypes = [c_int]
power_dll.closeDev.restype = c_int

power_dll.setAverage.argtypes = [c_int, c_ushort]
power_dll.setAverage.restype = c_int

power_dll.startTransfer.argtypes = [c_int]
power_dll.startTransfer.restype = c_int

power_dll.stopTransfer.argtypes = [c_int]
power_dll.stopTransfer.restype = c_int

power_dll.getSingleData.argtypes = [c_int, POINTER(c_double), POINTER(c_int)]
power_dll.getSingleData.restype = c_int

power_dll.getData.argtypes = [c_int, POINTER(PowerData), c_int]
power_dll.getData.restype = c_int

power_dll.releaseDev.argtypes = []
power_dll.releaseDev.restype = c_int

power_dll.isInited.argtypes = [c_int]
power_dll.isInited.restype = c_int

# 主流程
if __name__ == "__main__":
    try:
        # 1. 扫描设备
        print("步骤 1: 扫描设备...")
        dev_list = (c_int * 10)()
        num_devices = power_dll.scanDev(dev_list, 10)
        
        if num_devices <= 0:
            print("❌ 未发现设备")
            exit()
            
        print(f"✅ 发现 {num_devices} 个设备")
        dev_id = dev_list[0]
        print(f"使用设备 ID: {dev_id}")
        
        # 2. 打开设备
        print("\n步骤 2: 打开设备...")
        ret = power_dll.openDev(dev_id)
        if ret < 0:
            print(f"❌ 打开设备失败, 错误码: {ret}")
            exit()
        print("✅ 设备已打开")

        # 检查设备是否初始化成功
        sleep(1)
        ret = power_dll.isInited(dev_id)
        print(f"设备初始化: {ret}")
        
        # 3. 设置平均个数
        print("\n步骤 3: 设置平均个数...")
        ret = power_dll.setAverage(dev_id, c_ushort(20))
        if ret != 0:
            print(f"❌ 设置平均个数失败, 错误码: {ret}")
            power_dll.closeDev(dev_id)
            exit()
        print("✅ 平均个数已设置为 20")
        
        # 4. 启动采样传输
        print("\n步骤 4: 启动采样传输...")
        ret = power_dll.startTransfer(dev_id)
        if ret != 0:
            print(f"❌ 启动采样传输失败, 错误码: {ret}")
            power_dll.closeDev(dev_id)
            exit()
        print("✅ 采样传输已启动")
        
        # 5. 获取数据
        print("\n步骤 5: 获取数据...")
        print("等待 1 秒让设备采集数据...")
        time.sleep(1)
        
        # 获取单次数据
        power_val = c_double()
        msec = c_int()
        ret = power_dll.getSingleData(dev_id, byref(power_val), byref(msec))
        if ret == 0:
            print(f"✅ 单次采样数据: {power_val.value} nW @ {msec.value} ms")
        else:
            print(f"❌ 获取单次数据失败, 错误码: {ret}")
        
        # 获取批量数据
        data_count = 5
        buf = (PowerData * data_count)()
        ret = power_dll.getData(dev_id, buf, data_count)
        if ret > 0:
            print(f"✅ 批量采集到 {ret} 条数据:")
            for i in range(ret):
                print(f"  数据 {i}: {buf[i].power} nW @ {buf[i].msecs} ms")
        else:
            print(f"❌ 批量采集失败, 错误码: {ret}")
        
        # 6. 停止采样传输
        print("\n步骤 6: 停止采样传输...")
        ret = power_dll.stopTransfer(dev_id)
        if ret != 0:
            print(f"⚠️ 停止采样传输失败, 错误码: {ret}")
        else:
            print("✅ 采样传输已停止")
        
        # 7. 关闭设备
        print("\n步骤 7: 关闭设备...")
        ret = power_dll.closeDev(dev_id)
        if ret != 0:
            print(f"⚠️ 关闭设备失败, 错误码: {ret}")
        else:
            print("✅ 设备已关闭")
        
        # 8. 释放资源
        print("\n步骤 8: 释放DLL资源...")
        ret = power_dll.releaseDev()
        if ret == 0:
            print("✅ DLL资源已释放")
        else:
            print(f"⚠️ 释放DLL资源失败, 错误码: {ret}")
        
        print("\n✅ 所有操作完成")
        
    except Exception as e:
        print(f"❌ 程序执行过程中发生异常: {e}")
