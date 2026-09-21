"""统一运行无硬件回归测试：显式加载中文模块名，避开 unittest discover 的文件名过滤。"""

import importlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    suite = unittest.TestSuite()
    script = Path(__file__).resolve()
    for path in sorted(script.parent.glob("*回归测试.py")):
        if path == script:
            continue
        module = importlib.import_module(f"测试脚本.{path.stem}")
        suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
    if suite.countTestCases() == 0:
        raise RuntimeError("没有加载到回归测试")
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
