"""功率计 DLL 实机测试兼容入口；实际测试保存在测试脚本目录，导入本模块不会加载 DLL 或打开设备。"""

import importlib.util
from pathlib import Path


_script = Path(__file__).resolve().parents[1] / "测试脚本" / "功率计DLL测试.py"
_spec = importlib.util.spec_from_file_location("opticalpower_hardware_test", _script)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)

PowerData = _module.PowerData
load_library = _module.load_library
main = _module.main
dll_path = str(_module.DLL_PATH)


if __name__ == "__main__":
    raise SystemExit(main())
