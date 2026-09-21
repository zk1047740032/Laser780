# -*- coding: utf-8 -*-
"""v2 无硬件模拟测试：不接任何设备，用 mock 串口跑通完整监控流程

验证内容：
1. 正常采集：激光器 0xA9 参数 + 8 路功率写入 CSV（表头 41 列、行数增长）
2. 单路禁用：CH2 禁用后不轮询（mock 请求计数为 0）、CSV 该列留空
3. 低功率报警：CH3 注入 0.05mW 后触发预警、倒计时、延时自动关停
   （mock 激光器收到 0xA8 CurrentOnEN=0）
4. 继续/停止：报警解除恢复采集，stop 后线程干净退出

用法：python 测试脚本/v2无硬件模拟测试.py
"""
import csv
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import monitor
from devices.laser780 import Laser780
from devices.mock_serial import MockLaserSerial, MockOpmSerial
from devices.opm import OpmBus, OpmChannel

monitor.winsound = None   # 测试时不蜂鸣

FAILURES = []


def check(cond, name):
    print(f"  {'✓' if cond else '✗'} {name}")
    if not cond:
        FAILURES.append(name)


def wait_for(fn, timeout, step=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


class Recorder(monitor.EngineCallbacks):
    def __init__(self):
        self.logs = []
        self.states = []
        self.last_params = None
        self.updates = 0
        self.warn_enter = None
        self.countdowns = []
        self.off_results = []
        self.continued = False
        self.finished_reason = None

    def log(self, level, msg):
        self.logs.append((level, msg))

    def state_changed(self, state):
        self.states.append(state)

    def laser_params(self, params):
        self.last_params = params

    def channel_update(self, channel, power_mw):
        self.updates += 1

    def warning_enter(self, low):
        self.warn_enter = list(low)

    def warning_countdown(self, remaining_sec):
        self.countdowns.append(remaining_sec)

    def warning_laser_off(self, ok):
        self.off_results.append(ok)

    def warning_continue(self):
        self.continued = True

    def finished(self, reason):
        self.finished_reason = reason


def main():
    mock_laser = MockLaserSerial()
    mock_opm = MockOpmSerial()
    rec = Recorder()

    channels = []
    for m in range(4):
        for a in range(1, 9):
            channels.append(OpmChannel(m + 1, a))

    laser = Laser780("MOCK", transport=mock_laser, log=rec.log)
    bus = OpmBus(1, "MOCK", transport=mock_opm, log=rec.log)
    bus.channels = channels[0:8]
    channels[1].enabled = False   # CH2 禁用：不轮询、CSV 留空

    test_dir = tempfile.TemporaryDirectory(prefix="laser780-mock-")
    csv_path = os.path.join(test_dir.name, "v2_mock_test.csv")

    engine = monitor.MonitorEngine(
        laser, [bus], channels, csv_path,
        runtime_hours=1, interval_seconds=0.3,
        warning_delay_minutes=0.03,   # 1.8s 后自动关停
        alarm_threshold_mw=0.1,
        callbacks=rec)
    engine.start()

    print("== 1. 正常采集 ==")
    time.sleep(1.2)
    rows = read_rows(csv_path)
    check(len(rows) >= 3, f"CSV 已写入多行（{len(rows)} 行）")
    check(rows and len(rows[0]) == 41, "表头 41 列（时间+8 激光器参数+32 功率）")
    check(rec.last_params is not None and rec.last_params["current_act"] == 802,
          "激光器 0xA9 解析正确（current_act=802）")
    check(mock_opm.read_counts.get(1, 0) > 0, "CH1 参与轮询")
    check(mock_opm.read_counts.get(2, 0) == 0, "CH2 禁用后未被轮询")
    check(rows and rows[-1][10] == "", "CH2 在 CSV 中留空")

    print("== 2. 低功率报警与自动关停 ==")
    mock_opm.power_mw[3] = 0.05
    wait_for(lambda: rec.warn_enter, timeout=2)
    check(rec.warn_enter == [3], f"预警通道正确（{rec.warn_enter}）")
    check(any(r[11] == "0.05" for r in read_rows(csv_path)),
          "CH3 低功率值已记录（光学功率3 列）")
    check(monitor.STATE_WARNING in rec.states, "进入 warning 状态")
    rows_before = len(read_rows(csv_path))
    sent_off = wait_for(lambda: mock_laser.sent_off, timeout=4)
    check(bool(sent_off), "倒计时归零后发出关断指令（0xA8 CurrentOnEN=0）")
    check(bool(rec.off_results) and rec.off_results[-1] is True, "关停结果回调成功")
    check(len(read_rows(csv_path)) == rows_before, "预警期间暂停写 CSV")
    check(bool(rec.countdowns), "倒计时事件已推送")

    print("== 3. 继续恢复与停止 ==")
    mock_opm.power_mw[3] = 2.0
    engine.continue_monitor()
    check(rec.continued, "继续回调触发")
    time.sleep(1.0)
    rows_after = len(read_rows(csv_path))
    check(rows_after > rows_before, f"恢复后继续写 CSV（{rows_before} → {rows_after} 行）")
    engine.stop_monitor()
    engine.join(3)
    check(not engine._thread.is_alive(), "监控线程已退出")
    check(rec.finished_reason == "stopped", "结束原因 stopped")
    laser.close()
    bus.close()

    print()
    if FAILURES:
        print(f"失败 {len(FAILURES)} 项: {FAILURES}")
        sys.exit(1)
    print(f"全部通过。CSV: {csv_path}")
    test_dir.cleanup()


def read_rows(path):
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return [row for row in csv.reader(f)]


if __name__ == "__main__":
    main()
