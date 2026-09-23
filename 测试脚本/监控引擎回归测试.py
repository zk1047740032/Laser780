"""监控引擎无硬件回归测试：验证报警及时关停、故障隔离、计时及停止竞态。

覆盖独占 Excel、系统时间跳变、暂停计时、采集间隔、回调异常、主站异常、
无效读数、在途关停与继续、轮询回收期间禁止重启。所有设备均为内存桩，
不创建串口或发送真实硬件指令。运行：python 测试脚本/监控引擎回归测试.py
"""

import sys
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import monitor
from 测试脚本.xlsx测试工具 import read_sheet_rows, sheet_names


def wait_until(predicate, timeout=2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return bool(predicate())


def channel(number=1, enabled=True):
    return SimpleNamespace(ch=number, enabled=enabled, threshold_mw=None,
                           power_mw=None, online=False)


class Laser:
    def __init__(self):
        self.off_calls = 0
        self.query_calls = 0
        self.query_times = []
        self.query_hook = None
        self.off_hook = None

    def query(self):
        self.query_calls += 1
        self.query_times.append(time.monotonic())
        if self.query_hook:
            return self.query_hook()
        return {"current_act": 802}

    def laser_off(self):
        self.off_calls += 1
        if self.off_hook:
            return self.off_hook()
        return True


class Bus:
    def __init__(self, channels, power=1.0, master=1):
        self.channels = channels
        self.power = power
        self.master = master
        self.hook = None
        self.polls = 0

    def poll_once(self):
        self.polls += 1
        if self.hook:
            return self.hook()
        return [(c, self.power if c.enabled else None) for c in self.channels]


class Recorder(monitor.EngineCallbacks):
    def __init__(self):
        self.states = []
        self.logs = []
        self.warning = None
        self.countdowns = []
        self.off_results = []
        self.continues = 0
        self.finished_reason = None
        self.params = []
        self.updates = {}
        self.samples = []

    def log(self, level, message):
        self.logs.append((level, message))

    def state_changed(self, state):
        self.states.append(state)

    def laser_params(self, params):
        self.params.append(params)

    def channel_update(self, ch, power):
        self.updates[ch.ch] = power

    def sample_complete(self, timestamp, powers):
        self.samples.append((timestamp, powers))

    def warning_enter(self, low):
        self.warning = low

    def warning_countdown(self, remaining):
        self.countdowns.append(remaining)

    def warning_laser_off(self, ok):
        self.off_results.append(ok)

    def warning_continue(self):
        self.continues += 1

    def finished(self, reason):
        self.finished_reason = reason


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(patch.stopall)
        patch.object(monitor, "winsound", None).start()
        self.path = Path(self.temp.name) / "data.xlsx"
        self.laser = Laser()
        self.channels = [channel()]
        self.bus = Bus(self.channels)
        self.rec = Recorder()

    def make_engine(self, **kwargs):
        settings = dict(runtime_hours=1, interval_seconds=0.02,
                        warning_delay_minutes=10, alarm_threshold_mw=0.1,
                        callbacks=self.rec)
        settings.update(kwargs)
        buses = settings.pop("buses", [self.bus])
        engine = monitor.MonitorEngine(self.laser, buses, self.channels,
                                       self.path, **settings)

        def cleanup():
            engine.stop_monitor()
            self.assertTrue(engine.join(3), "内存桩测试线程必须完整退出")

        self.addCleanup(cleanup)
        return engine

    def read_rows(self, sheet_name="主站1"):
        return read_sheet_rows(self.path, sheet_name)

    def test_existing_xlsx_is_not_overwritten_and_states_are_ordered(self):
        original = b"old monitoring record\n"
        self.path.write_bytes(original)
        engine = self.make_engine()
        self.assertTrue(engine.start())
        self.assertTrue(engine.join(2))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.rec.states, [monitor.STATE_RUNNING, monitor.STATE_STOPPED])
        self.assertEqual(self.rec.finished_reason, "error")
        self.assertEqual(self.laser.query_calls, 0)

    def test_each_sample_is_committed_to_durable_journal(self):
        engine = self.make_engine()
        engine.start()
        self.assertTrue(wait_until(lambda: engine.data_count >= 2))
        committed_count = engine.data_count
        journal = Path(str(self.path) + monitor.XlsxRecorder.JOURNAL_SUFFIX)
        self.assertTrue(journal.exists())
        self.assertFalse(self.path.exists())
        connection = sqlite3.connect(journal)
        try:
            saved_count = connection.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
        finally:
            connection.close()
        self.assertGreaterEqual(saved_count, committed_count)

        engine.stop_monitor()
        self.assertTrue(engine.join(2))
        self.assertTrue(self.path.exists())
        self.assertFalse(journal.exists())

    def test_incomplete_journal_is_recovered_to_xlsx(self):
        recorder = monitor.XlsxRecorder(self.path, [self.bus])
        recorder.__enter__()
        recorder.write_sample(datetime(2026, 9, 22, 12, 0, 0),
                              {"current_act": 802}, {id(self.channels[0]): 1.25})
        journal = Path(recorder.journal_path)
        recorder.connection.close()
        recorder.connection = None

        messages = monitor.recover_recordings(self.temp.name)

        self.assertEqual(messages[0][0], "SUCCESS")
        self.assertTrue(self.path.exists())
        self.assertFalse(journal.exists())
        self.assertEqual(self.read_rows()[1][-1], "1.25")

    def test_xlsx_failure_during_low_power_preserves_delayed_shutdown(self):
        self.bus.power = 0
        with patch.object(monitor.XlsxRecorder, "write_sample",
                          side_effect=OSError("模拟数据行写入时磁盘已满")):
            engine = self.make_engine(warning_delay_minutes=0.06 / 60)
            engine.start()
            self.assertTrue(engine.join(1))
        self.assertEqual(self.rec.warning, [1])
        self.assertEqual(self.rec.off_results, [True])
        self.assertEqual(self.rec.finished_reason, "error")
        self.assertEqual(engine.data_count, 0)
        self.assertEqual(self.laser.off_calls, 1)

    def test_continue_after_record_failure_finishes_error_without_reusing_file(self):
        self.bus.power = 0
        writes = []
        error_waiting = threading.Event()
        original_log = self.rec.log

        def failed_write(*args):
            writes.append(args)
            raise OSError("模拟文件记录失败")

        def log(level, message):
            original_log(level, message)
            if "采集已异常终止" in message:
                error_waiting.set()

        self.rec.log = log
        with patch.object(monitor.XlsxRecorder, "write_sample", side_effect=failed_write):
            engine = self.make_engine()
            engine.start()
            self.assertTrue(error_waiting.wait(1))
            self.assertTrue(engine.continue_monitor())
            self.assertTrue(engine.join(1))
        self.assertEqual(self.rec.finished_reason, "error")
        self.assertEqual(self.rec.continues, 1)
        self.assertEqual(len(writes), 1)
        self.assertEqual(self.laser.off_calls, 0)

    def test_runtime_expiry_does_not_wait_for_long_sample_interval(self):
        engine = self.make_engine(runtime_hours=0.12 / 3600, interval_seconds=5)
        started = time.monotonic()
        engine.start()
        self.assertTrue(engine.join(1))
        self.assertLess(time.monotonic() - started, 0.8)
        self.assertEqual(self.rec.finished_reason, "runtime_reached")
        self.assertEqual(len(self.read_rows()), 2)
        elapsed = engine.elapsed_effective()
        time.sleep(0.04)
        self.assertEqual(engine.elapsed_effective(), elapsed)

    def test_warning_shutdown_does_not_wait_for_long_sample_interval(self):
        self.bus.power = 0.01
        engine = self.make_engine(interval_seconds=5, warning_delay_minutes=0.05 / 60)
        engine.start()
        self.assertTrue(wait_until(lambda: bool(self.rec.off_results), timeout=0.8))
        self.assertEqual(self.rec.off_results, [True])
        self.assertEqual(self.rec.countdowns[-1], 0)
        self.assertEqual(self.rec.states[:2], [monitor.STATE_RUNNING, monitor.STATE_WARNING])
        self.assertEqual(self.laser.query_calls, 1)

    def test_last_slow_sample_warning_is_not_cancelled_by_runtime_expiry(self):
        def slow_query():
            time.sleep(0.05)
            return {"current_act": 802}

        self.laser.query_hook = slow_query
        self.bus.power = 0
        engine = self.make_engine(runtime_hours=0.02 / 3600, warning_delay_minutes=0)
        engine.start()
        self.assertTrue(wait_until(lambda: bool(self.rec.off_results)))
        self.assertEqual(self.rec.off_results, [True])
        self.assertEqual(engine.state, monitor.STATE_WARNING)
        self.assertIsNone(self.rec.finished_reason)
        self.assertTrue(engine.continue_monitor())
        self.assertTrue(engine.join(1))
        self.assertEqual(self.rec.finished_reason, "runtime_reached")

    def test_monotonic_clock_and_pause_exclusion(self):
        self.bus.power = 0.01
        engine = self.make_engine()
        with patch.object(monitor.time, "time", side_effect=AssertionError("不可用系统时钟计时")):
            engine.start()
            self.assertTrue(wait_until(lambda: self.rec.warning is not None))
            elapsed = engine.elapsed_effective()
            time.sleep(0.06)
            self.assertAlmostEqual(engine.elapsed_effective(), elapsed, delta=0.001)
            self.bus.power = 1
            self.assertTrue(engine.continue_monitor())
            self.assertTrue(wait_until(lambda: engine.data_count > 1))
            time.sleep(0.03)
            self.assertGreater(engine.elapsed_effective(), elapsed + 0.02)
            engine.stop_monitor()
            stopped = engine.elapsed_effective()
            self.assertTrue(engine.join(2))
            self.assertEqual(engine.elapsed_effective(), stopped)

    def test_sample_interval_accounts_for_collection_time(self):
        def delayed_query():
            time.sleep(0.055)
            return {"current_act": 802}

        self.laser.query_hook = delayed_query
        engine = self.make_engine(interval_seconds=0.08)
        engine.start()
        self.assertTrue(wait_until(lambda: len(self.laser.query_times) >= 3))
        gaps = [b - a for a, b in zip(self.laser.query_times, self.laser.query_times[1:])]
        self.assertTrue(all(0.055 < gap < 0.125 for gap in gaps), gaps)

    def test_master_failure_preserves_healthy_master_and_marks_failed_channels(self):
        bad_channel = channel(9)
        bad_channel.power_mw = 8
        bad_channel.online = True
        self.channels.append(bad_channel)
        self.bus.channels = self.channels[:1]
        bad_bus = Bus([bad_channel], master=2)

        def broken_poll():
            raise OSError("模拟主站掉线")

        bad_bus.hook = broken_poll
        engine = self.make_engine(buses=[self.bus, bad_bus])
        engine.start()
        self.assertTrue(wait_until(lambda: self.rec.warning is not None))
        self.assertEqual(self.rec.warning, [9])
        self.assertFalse(bad_channel.online)
        self.assertIsNone(bad_channel.power_mw)
        self.assertEqual(self.rec.updates, {1: 1.0, 9: None})
        self.assertTrue(engine.running)
        engine.stop_monitor()
        self.assertTrue(engine.join(2))
        self.assertEqual(sheet_names(self.path), ["主站1", "主站2"])
        self.assertEqual(self.read_rows("主站1")[1][-1], "1.0")
        self.assertEqual(self.read_rows("主站2")[1][-1], "")

    def test_four_masters_are_saved_to_separate_sheets(self):
        self.channels = [channel(number) for number in range(1, 33)]
        buses = [Bus(self.channels[index * 8:(index + 1) * 8], master=index + 1)
                 for index in range(4)]
        engine = self.make_engine(buses=buses)
        engine.start()
        self.assertTrue(wait_until(lambda: engine.data_count >= 1))
        engine.stop_monitor()
        self.assertTrue(engine.join(2))

        self.assertEqual(sheet_names(self.path), ["主站1", "主站2", "主站3", "主站4"])
        self.assertTrue(self.rec.samples)
        sample_time, sample_powers = self.rec.samples[0]
        self.assertIsInstance(sample_time, datetime)
        self.assertEqual(set(sample_powers), set(range(1, 33)))
        self.assertTrue(all(value == 1.0 for value in sample_powers.values()))
        for master in range(1, 5):
            rows = self.read_rows(f"主站{master}")
            self.assertEqual(len(rows[0]), 17)
            self.assertEqual(rows[0][-1], f"光学功率{master * 8}")
            self.assertEqual(len(rows), engine.data_count + 1)

    def test_laser_query_and_callback_exceptions_do_not_abort_collection(self):
        def broken_query():
            raise OSError("模拟激光器查询异常")

        def broken_callback(*args):
            raise RuntimeError("模拟界面回调异常")

        self.laser.query_hook = broken_query
        self.rec.laser_params = broken_callback
        self.rec.stats = broken_callback
        engine = self.make_engine()
        engine.start()
        self.assertTrue(wait_until(lambda: engine.data_count >= 2))
        engine.stop_monitor()
        self.assertTrue(engine.join(2))
        self.assertEqual(self.rec.finished_reason, "stopped")
        self.assertEqual(self.read_rows()[1][1:9], [""] * 8)
        self.assertEqual(self.read_rows()[1][-1], "1.0")

    def test_non_finite_power_triggers_warning_and_is_not_written(self):
        self.bus.power = float("nan")
        engine = self.make_engine()
        engine.start()
        self.assertTrue(wait_until(lambda: self.rec.warning is not None))
        self.assertEqual(self.rec.warning, [1])
        engine.stop_monitor()
        self.assertTrue(engine.join(2))
        self.assertEqual(self.read_rows()[1][-1], "")
        self.assertFalse(self.channels[0].online)

    def test_disabled_and_unconnected_channels_are_cleared_without_warning(self):
        self.channels[0].enabled = False
        inactive = channel(9)
        inactive.power_mw = 8
        inactive.online = True
        self.channels.append(inactive)
        self.bus.channels = self.channels[:1]
        engine = self.make_engine()
        engine.start()
        self.assertTrue(wait_until(lambda: engine.data_count >= 1))
        self.assertIsNone(self.rec.warning)
        self.assertTrue(wait_until(lambda: len(self.rec.updates) == 2))
        self.assertEqual(self.rec.updates, {1: None, 9: None})
        self.assertFalse(inactive.online)
        engine.stop_monitor()
        self.assertTrue(engine.join(2))
        self.assertEqual(self.read_rows()[1][-1], "")

    def test_enabling_unpolled_channel_does_not_trigger_false_warning(self):
        self.channels[0].enabled = False
        entered, release = threading.Event(), threading.Event()

        def held_poll():
            entered.set()
            release.wait(2)
            return [(self.channels[0], None)]

        self.bus.hook = held_poll
        engine = self.make_engine(interval_seconds=5)
        self.addCleanup(release.set)
        engine.start()
        self.assertTrue(entered.wait(1))
        self.channels[0].enabled = True
        release.set()
        self.assertTrue(wait_until(lambda: engine.data_count == 1))
        self.assertIsNone(self.rec.warning)
        engine.stop_monitor()
        self.assertTrue(engine.join(2))
        self.assertEqual(self.read_rows()[1][-1], "")

    def test_shutdown_exception_retries_without_terminating_warning(self):
        self.bus.power = 0

        def fail_once():
            if self.laser.off_calls == 1:
                raise OSError("模拟关停异常")
            return True

        self.laser.off_hook = fail_once
        engine = self.make_engine(warning_delay_minutes=0)
        engine.start()
        self.assertTrue(wait_until(lambda: self.rec.off_results == [False, True], timeout=2))
        self.assertEqual(engine.state, monitor.STATE_WARNING)
        self.assertTrue(engine.laser_off_sent)

    def test_continue_during_shutdown_waits_without_blocking_caller(self):
        entered, release = threading.Event(), threading.Event()

        def held_off():
            entered.set()
            release.wait(2)
            return True

        self.bus.power = 0
        self.laser.off_hook = held_off
        engine = self.make_engine(warning_delay_minutes=0)
        self.addCleanup(release.set)
        engine.start()
        self.assertTrue(entered.wait(1))
        self.bus.power = 1
        started = time.monotonic()
        self.assertTrue(engine.continue_monitor())
        self.assertLess(time.monotonic() - started, 0.1)
        self.assertTrue(engine.warning_active)
        self.assertEqual(self.rec.continues, 0)
        release.set()
        self.assertTrue(wait_until(lambda: self.rec.continues == 1 and engine.data_count >= 2))
        self.assertFalse(engine.warning_active)
        self.assertEqual(self.laser.off_calls, 1)

    def test_stop_waits_for_poll_and_forbids_restart_or_late_warning(self):
        entered, release = threading.Event(), threading.Event()

        def held_poll():
            entered.set()
            release.wait(2)
            return [(self.channels[0], 0)]

        self.bus.hook = held_poll
        engine = self.make_engine(warning_delay_minutes=0)
        self.addCleanup(release.set)
        engine.start()
        self.assertTrue(entered.wait(1))
        engine.stop_monitor()
        self.assertFalse(engine.running)
        self.assertTrue(engine.is_alive())
        self.assertFalse(engine.join(0.01))
        self.assertFalse(engine.start())
        self.assertIsNone(self.rec.finished_reason)
        release.set()
        self.assertTrue(engine.join(2))
        self.assertFalse(engine.is_alive())
        self.assertEqual(self.laser.off_calls, 0)
        self.assertIsNone(self.rec.warning)
        self.assertEqual(self.read_rows(), [["时间"] + [name for _, name in monitor.LASER_DATA_FIELDS]
                                           + ["光学功率1"]])

    def test_invalid_timing_or_threshold_rejected(self):
        for values in ({"runtime_hours": float("inf")}, {"interval_seconds": 0},
                       {"warning_delay_minutes": -1}, {"alarm_threshold_mw": float("nan")}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.make_engine(**values)


if __name__ == "__main__":
    unittest.main(verbosity=2)
