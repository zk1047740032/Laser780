import ctypes
from ctypes import c_int, c_double, c_ushort, c_longlong, POINTER, byref
import time

dll_path = r"./dll/OpticalPowerLibrary.dll"
power_dll = ctypes.CDLL(dll_path)

class PowerData(ctypes.Structure):
    _fields_ = [
        ("msecs", c_longlong),
        ("power", c_double)
    ]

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


def main():
    max_devices = 8
    dev_list = (c_int * max_devices)()
    num_devices = power_dll.scanDev(dev_list, max_devices)

    if num_devices <= 0:
        print("未发现设备")
        return

    print(f"发现 {num_devices} 个设备")

    opened_devices = []
    for i in range(num_devices):
        try_dev_id = dev_list[i]
        ret = power_dll.openDev(try_dev_id)
        if ret >= 0:
            opened_devices.append(try_dev_id)
            print(f"设备 {try_dev_id} 已打开")
        else:
            print(f"设备 {try_dev_id} 打开失败, 错误码: {ret}")

    if not opened_devices:
        print("无法打开任何设备")
        return

    print(f"已连接 {len(opened_devices)} 个设备")

    time.sleep(1)

    for dev_id in opened_devices:
        ret = power_dll.setAverage(dev_id, c_ushort(20))
        if ret != 0:
            print(f"设备 {dev_id} 设置平均个数失败, 错误码: {ret}")

    for dev_id in opened_devices:
        ret = power_dll.startTransfer(dev_id)
        if ret != 0:
            print(f"设备 {dev_id} 启动采样传输失败, 错误码: {ret}")
        else:
            print(f"设备 {dev_id} 采样传输已启动")

    try:
        while True:
            parts = []
            for dev_id in opened_devices:
                power_val = c_double()
                msec = c_int()
                ret = power_dll.getSingleData(dev_id, byref(power_val), byref(msec))
                if ret == 0:
                    parts.append(f"{power_val.value / 1000000:.6f} mW")
                else:
                    parts.append("err")
            print(f"功率: {' | '.join(parts)} [mW]")
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n停止采集...")

    for dev_id in opened_devices:
        power_dll.stopTransfer(dev_id)
    print("采样传输已停止")

    for dev_id in opened_devices:
        power_dll.closeDev(dev_id)
    print("设备已关闭")

    ret = power_dll.releaseDev()
    print("DLL资源已释放")


if __name__ == "__main__":
    main()