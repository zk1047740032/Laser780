"""功率计 DLL 实机通信测试：扫描、打开、采样，所有退出路径均尝试停止传输、关闭设备及释放资源。"""

import ctypes
from ctypes import c_int, c_double, c_ushort, c_longlong, POINTER, byref
from pathlib import Path
import time


DLL_PATH = Path(__file__).resolve().parents[1] / "dll" / "OpticalPowerLibrary.dll"


class PowerData(ctypes.Structure):
    _fields_ = [("msecs", c_longlong), ("power", c_double)]


def load_library(path=None):
    """仅显式运行时加载 DLL，保持现有供应商函数签名。"""
    library = ctypes.CDLL(str(path or DLL_PATH))
    prototypes = {
        "scanDev": [POINTER(c_int), c_int],
        "openDev": [c_int],
        "closeDev": [c_int],
        "setAverage": [c_int, c_ushort],
        "startTransfer": [c_int],
        "stopTransfer": [c_int],
        "getSingleData": [c_int, POINTER(c_double), POINTER(c_int)],
        "getData": [c_int, POINTER(PowerData), c_int],
        "releaseDev": [],
        "isInited": [c_int],
    }
    for name, argtypes in prototypes.items():
        function = getattr(library, name)
        function.argtypes = argtypes
        function.restype = c_int
    return library


def main(power_dll=None):
    opened = False
    transfer_attempted = False
    success = False
    cleanup_ok = True
    dev_id = None
    try:
        if power_dll is None:
            print(f"DLL 路径: {DLL_PATH}")
            power_dll = load_library()
        print("步骤 1: 扫描设备...")
        dev_list = (c_int * 10)()
        num_devices = power_dll.scanDev(dev_list, len(dev_list))
        if num_devices <= 0:
            print("未发现设备")
            return 1
        dev_id = dev_list[0]
        print(f"发现 {num_devices} 个设备，使用设备 ID: {dev_id}")

        print("步骤 2: 打开设备...")
        ret = power_dll.openDev(dev_id)
        if ret < 0:
            print(f"打开设备失败，错误码: {ret}")
            return 1
        opened = True
        time.sleep(1)
        print(f"设备初始化: {power_dll.isInited(dev_id)}")

        print("步骤 3: 设置平均个数...")
        ret = power_dll.setAverage(dev_id, c_ushort(20))
        if ret != 0:
            print(f"设置平均个数失败，错误码: {ret}")
            return 1

        print("步骤 4: 启动采样传输...")
        transfer_attempted = True
        ret = power_dll.startTransfer(dev_id)
        if ret != 0:
            print(f"启动采样传输失败，错误码: {ret}")
            return 1
        time.sleep(1)

        print("步骤 5: 获取数据...")
        power_val, msec = c_double(), c_int()
        ret = power_dll.getSingleData(dev_id, byref(power_val), byref(msec))
        if ret == 0:
            print(f"单次采样数据: {power_val.value} nW @ {msec.value} ms")
        else:
            print(f"获取单次数据失败，错误码: {ret}")
        single_ok = ret == 0
        data_count = 5
        buf = (PowerData * data_count)()
        ret = power_dll.getData(dev_id, buf, data_count)
        if 0 < ret <= data_count:
            for i in range(ret):
                print(f"数据 {i}: {buf[i].power} nW @ {buf[i].msecs} ms")
            success = single_ok
        else:
            print(f"批量采集失败或返回数量越界: {ret}")
    except Exception as e:
        print(f"程序执行过程中发生异常: {e}")
    finally:
        if power_dll is not None:
            cleanup = []
            if transfer_attempted:
                cleanup.append(("停止采样", "stopTransfer", (dev_id,)))
            if opened:
                cleanup.append(("关闭设备", "closeDev", (dev_id,)))
            cleanup.append(("释放 DLL 资源", "releaseDev", ()))
            for label, name, args in cleanup:
                try:
                    ret = getattr(power_dll, name)(*args)
                    if ret != 0:
                        cleanup_ok = False
                        print(f"{label}失败，错误码: {ret}")
                except Exception as e:
                    cleanup_ok = False
                    print(f"{label}失败: {e}")
    return 0 if success and cleanup_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
