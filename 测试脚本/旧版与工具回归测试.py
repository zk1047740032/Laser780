"""无硬件回归测试：验证旧版串口字段和帧校验、功率计工具导入及响应校验、GUI 延迟错误和重复报警。"""

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load_module(relative):
    spec = importlib.util.spec_from_file_location(Path(relative).stem, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    with patch("serial.Serial", side_effect=AssertionError("测试不得打开串口")):
        spec.loader.exec_module(module)
    return module


class FakeSerial:
    def __init__(self, response):
        self.response = response
        self.written = []

    def reset_input_buffer(self):
        pass

    def write(self, data):
        self.written.append(data)
        return len(data)

    def read(self, size):
        return self.response


class LegacyRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with contextlib.redirect_stdout(io.StringIO()):
            cls.gui = load_module("main.py")
        cls.readers = [load_module(name) for name in ("780数据读取.py", "780串口通信.py")]
        cls.meters = [load_module("测试脚本/" + name) for name in (
            "功率计扫描.py", "功率计改址.py", "功率计通信测试.py", "功率计诊断.py")]
        cls.calculator = load_module("tools/CRC计算器.py")

    def test_importing_hardware_tools_does_not_open_serial_or_parse_arguments(self):
        with patch.object(sys, "argv", ["pytest", "--unknown", "not-a-number"]), \
                contextlib.redirect_stdout(io.StringIO()):
            for name in ("功率计扫描.py", "功率计改址.py", "功率计通信测试.py", "功率计诊断.py"):
                load_module("测试脚本/" + name)

    def test_laser_field_offsets_and_frame_integrity(self):
        for module in self.readers:
            laser = module.Laser780.__new__(module.Laser780)
            laser.log = Mock()
            data = bytearray(40)
            data[14:18] = bytes.fromhex("12 09 C4 34")
            data[31:34] = bytes.fromhex("01 23 45")
            payload = bytes([0, 0x64, 0xB7, 40]) + data
            frame = b"\x50" + payload + bytes(laser.calculate_crc(payload)) + b"\r\n"
            parsed = laser.parse_query_response(frame)
            self.assertEqual(parsed["current_backup_act"], 0x1234)
            self.assertEqual(parsed["temp_diode_act"], 25.0)
            self.assertEqual(parsed["pd1"], 0x012345)
            for index in (0, 1, 2, 3, 4, 10, 45, 46, 47, 48):
                broken = bytearray(frame)
                broken[index] ^= 1
                with self.subTest(module=module.__name__, index=index):
                    self.assertIsNone(laser.parse_query_response(bytes(broken)))
            self.assertIsNone(laser.parse_query_response(frame[:-1]))
            self.assertIsNone(laser.parse_query_response(frame + b"\x00"))
            wrong_address = bytearray(frame)
            wrong_address[2] = 0x65
            wrong_address[-4:-2] = bytes(laser.calculate_crc(wrong_address[1:-4]))
            self.assertIsNone(laser.parse_query_response(bytes(wrong_address)))

    def test_modbus_tools_reject_other_addresses_and_wrong_byte_counts(self):
        for module in self.meters:
            def read(response):
                serial = FakeSerial(response)
                if hasattr(module, "read_regs"):
                    return module.read_regs(serial, 1, 0, 2)
                if hasattr(module, "try_read"):
                    return module.try_read(serial, 1, count=2)
                meter = module.OPM.__new__(module.OPM)
                meter.ser, meter.slave = serial, 1
                with contextlib.redirect_stdout(io.StringIO()):
                    return meter.read_regs(3, 0, 2)

            def frame(body):
                return body + module.crc16(body)

            valid = frame(bytes.fromhex("01 03 04 00 01 00 02"))
            with self.subTest(module=module.__name__):
                self.assertIsNotNone(read(valid))
                self.assertIsNone(read(frame(bytes.fromhex("02 03 04 00 01 00 02"))))
                self.assertIsNone(read(frame(bytes.fromhex("01 03 02 00 01"))))
                self.assertIsNone(read(frame(bytes.fromhex("01 03 06 00 01 00 02"))))
                self.assertIsNone(read(valid[:-1] + bytes([valid[-1] ^ 1])))

    def test_crc_parser_rejects_empty_prefix_and_short_frames(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertIsNone(self.calculator.parse_bytes("0x"))
            self.calculator.show(b"\x01")
        self.assertIn("至少需要", output.getvalue())
        request = self.calculator.parse_bytes("0A 04 00 29 00 02")
        self.assertEqual(request, bytes.fromhex("0A0400290002"))
        self.assertEqual(self.calculator.crc16(b"123456789"), bytes.fromhex("374B"))

    def test_worker_error_message_survives_deferred_execution(self):
        callbacks, logs = [], []
        app = SimpleNamespace(_post_ui=callbacks.append,
                              _on_monitor_stop=Mock(),
                              _log_message=lambda message, level: logs.append(message))
        with patch("builtins.open", side_effect=OSError("模拟磁盘故障")):
            self.gui.LaserMeterApp._monitor_worker(app, "unused.csv", 10, 1, 1)
        for callback in callbacks:
            callback()
        self.assertEqual(logs, ["监控出错: 模拟磁盘故障"])
        app._on_monitor_stop.assert_called_once()

    def test_power_reader_treats_nonfinite_and_failed_values_as_missing(self):
        reader = self.gui.PowerReader.__new__(self.gui.PowerReader)
        reader.meter_count = 3
        reader.log = Mock()
        children = [Mock() for _ in range(13)]
        children[5].window_text.return_value = "nan"
        children[8].window_text.return_value = "inf"
        children[11].window_text.return_value = "2.5"
        reader.table_control = Mock()
        reader.table_control.children.return_value = children
        self.assertEqual(reader.read_power(), [None, None, 2.5])
        reader.table_control.children.side_effect = RuntimeError("窗口关闭")
        self.assertEqual(reader.read_power(), [None, None, None])

    def test_alarm_thread_waits_for_a_second_warning(self):
        app = SimpleNamespace(running=True, alarm_running=True, stop_event=Mock())
        app.stop_event.is_set.side_effect = [False, False, False, True]
        app.stop_event.wait.side_effect = lambda seconds: setattr(app, "alarm_running", True)
        with patch.object(self.gui.winsound, "Beep",
                          side_effect=lambda *args: setattr(app, "alarm_running", False)) as beep:
            self.gui.LaserMeterApp._play_alarm_sound(app)
        self.assertEqual(beep.call_count, 2)

    def test_continue_does_not_block_ui_while_shutdown_is_running(self):
        app = SimpleNamespace(running=True, warning_active=True, stop_event=Mock(),
                              _warning_lock=Mock(), continue_button=Mock(), root=Mock(),
                              _continue_monitor=Mock(), _log_message=Mock())
        app.stop_event.is_set.return_value = False
        app._warning_lock.acquire.return_value = False
        self.gui.LaserMeterApp._continue_monitor(app)
        app._warning_lock.acquire.assert_called_once_with(blocking=False)
        app.root.after.assert_called_once_with(50, app._continue_monitor)
        app._log_message.assert_not_called()

    def test_old_alarm_thread_cannot_join_a_new_monitor_session(self):
        old_stop = threading.Event()
        old_stop.set()
        app = SimpleNamespace(running=True, alarm_running=True, stop_event=threading.Event())
        with patch.object(self.gui.winsound, "Beep") as beep:
            self.gui.LaserMeterApp._play_alarm_sound(app, old_stop)
        beep.assert_not_called()

    def test_invalid_monitor_parameters_are_rejected_before_connections(self):
        def variable(value):
            return SimpleNamespace(get=lambda: value)

        app = SimpleNamespace(running=False, collection_thread=None,
                              file_path_var=variable("unused.csv"), meter_count_var=variable(1),
                              runtime_var=variable(24), interval_var=variable(-1),
                              warning_delay_var=variable(10), alarm_threshold_var=variable(0.1))
        with patch.object(self.gui, "PYW_AVAILABLE", True), \
                patch.object(self.gui.messagebox, "showerror") as error, \
                patch.object(self.gui, "Laser780_UIAuto") as laser:
            self.gui.LaserMeterApp._start_monitor(app)
        error.assert_called_once()
        laser.assert_not_called()

    def worker_fixture(self, stop_during_read=False):
        app = self.gui.LaserMeterApp.__new__(self.gui.LaserMeterApp)
        app.running = True
        app.stop_event = threading.Event()
        app._warning_lock = threading.RLock()
        app.warning_active = False
        app.laser_off_clicked = False
        app.alarm_threshold = 0.1
        app.alarm_thread = None
        app.warning_delay_minutes = 10
        app.data_count = 0
        app._post_ui = Mock()
        app.laser = Mock()
        app.power_reader = Mock()

        def read_power():
            if stop_during_read:
                app.stop_event.set()
            return [float("nan")]

        app.power_reader.read_power.side_effect = read_power
        app.pause_event = Mock()
        app.pause_event.is_set.side_effect = [True, False]
        app.pause_event.wait.side_effect = lambda **kwargs: setattr(app, "running", False)
        return app

    def test_warning_countdown_does_not_wait_for_sampling_interval(self):
        app = self.worker_fixture()
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(self.gui, "Thread"), \
                patch.object(self.gui.time, "sleep", side_effect=AssertionError("报警后不应等待采集间隔")):
            app._monitor_worker(str(Path(directory) / "data.csv"), 60, 60, 1)
        self.assertTrue(app.warning_active)
        self.assertEqual(app.data_count, 1)
        app.pause_event.wait.assert_called_once()

    def test_stopped_collection_does_not_raise_an_alarm(self):
        app = self.worker_fixture(stop_during_read=True)
        with tempfile.TemporaryDirectory() as directory, patch.object(self.gui, "Thread") as thread:
            app._monitor_worker(str(Path(directory) / "data.csv"), 60, 60, 1)
        self.assertFalse(app.warning_active)
        self.assertEqual(app.data_count, 0)
        thread.assert_not_called()

    def test_legacy_save_preserves_v2_configuration(self):
        def variable(value):
            return SimpleNamespace(get=lambda: value)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text('{"laser_com": "COM9", "channels": [{"ch": 1}]}', encoding="utf-8")
            app = SimpleNamespace(CONFIG_PATH=str(path), _log_message=Mock(),
                                  laser_path_var=variable("laser.exe"), laser_title_var=variable("Laser"),
                                  power_path_var=variable("opm.exe"), meter_count_var=variable(2),
                                  runtime_var=variable(24), interval_var=variable(1),
                                  warning_delay_var=variable(10), alarm_threshold_var=variable(0.1))
            self.gui.LaserMeterApp._save_config(app)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["laser_com"], "COM9")
            self.assertEqual(saved["channels"], [{"ch": 1}])
            self.assertEqual(saved["meter_count"], 2)

    def test_dll_import_is_passive_and_path_does_not_depend_on_working_directory(self):
        with patch("ctypes.CDLL", side_effect=AssertionError("导入不得加载 DLL")):
            module = load_module("dll/opticalpower_test.py")
        self.assertEqual(Path(module.dll_path), ROOT / "dll" / "OpticalPowerLibrary.dll")
        library = Mock()
        with patch("ctypes.CDLL", return_value=library) as loader:
            module.load_library()
        loader.assert_called_once_with(str(ROOT / "dll" / "OpticalPowerLibrary.dll"))

    def dll_fixture(self):
        module = load_module("测试脚本/功率计DLL测试.py")
        library = Mock()
        for name in ("openDev", "closeDev", "setAverage", "startTransfer", "stopTransfer",
                     "getSingleData", "releaseDev", "isInited"):
            getattr(library, name).return_value = 0
        library.scanDev.return_value = 1
        library.getData.return_value = 1
        return module, library

    def test_dll_failure_paths_release_every_acquired_resource(self):
        for failure, stopped, closed in (("scanDev", False, False),
                                         ("openDev", False, False),
                                         ("setAverage", False, True),
                                         ("startTransfer", True, True),
                                         ("getData", True, True)):
            module, library = self.dll_fixture()
            getattr(library, failure).return_value = -1
            with self.subTest(failure=failure), patch.object(module.time, "sleep"), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(module.main(library), 1)
                self.assertEqual(library.stopTransfer.call_count, int(stopped))
                self.assertEqual(library.closeDev.call_count, int(closed))
                library.releaseDev.assert_called_once()

    def test_dll_cleanup_continues_when_stop_or_close_raises(self):
        module, library = self.dll_fixture()
        library.getSingleData.side_effect = RuntimeError("模拟采集失败")
        library.stopTransfer.side_effect = RuntimeError("模拟停止失败")
        library.closeDev.side_effect = RuntimeError("模拟关闭失败")
        with patch.object(module.time, "sleep"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(module.main(library), 1)
        library.stopTransfer.assert_called_once()
        library.closeDev.assert_called_once()
        library.releaseDev.assert_called_once()

    def test_dll_success_and_oversized_result_are_handled(self):
        for count, expected in ((1, 0), (6, 1)):
            module, library = self.dll_fixture()
            library.getData.return_value = count
            with self.subTest(count=count), patch.object(module.time, "sleep"), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(module.main(library), expected)
                library.stopTransfer.assert_called_once()
                library.closeDev.assert_called_once()
                library.releaseDev.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
