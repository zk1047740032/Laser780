"""界面回归测试：无硬件验证异步自检/取消、功率曲线、串口回收、状态显示和波长写入。"""

import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from pathlib import Path
from datetime import datetime
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt5.QtWidgets import QApplication, QMessageBox
import config
import main_v2
import monitor
from 测试脚本.xlsx测试工具 import sheet_names


class UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        cfg = config.default_config()
        cfg["mock_mode"] = True
        cfg["csv_last_dir"] = self.temp.name
        patches = [patch.object(main_v2.config_mod, "load", return_value=(cfg, None)),
                   patch.object(main_v2.config_mod, "save"),
                   patch.object(main_v2, "list_com_ports", return_value=[]),
                   patch.object(monitor, "winsound", None),
                   patch.object(QMessageBox, "critical", return_value=QMessageBox.Ok),
                   patch.object(QMessageBox, "warning", return_value=QMessageBox.Ok),
                   patch.object(QMessageBox, "information", return_value=QMessageBox.Ok)]
        for mock_patch in patches:
            mock_patch.start()
            self.addCleanup(mock_patch.stop)
        self.window = main_v2.MainWindow()
        self.addCleanup(self.cleanup_window)

    def wait_for(self, condition, timeout=4):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if condition():
                return
            time.sleep(0.005)
        self.fail("等待界面条件超时")

    def cleanup_window(self):
        self.window.close()
        self.wait_for(lambda: not self.window._lifecycle_timer.isActive(), timeout=8)

    def start(self):
        self.window._start_monitor()
        self.wait_for(lambda: self.window.engine is not None and self.window.engine.data_count > 0)

    def stop(self):
        self.window._stop_monitor()
        self.wait_for(lambda: not self.window._buses and self.window.start_btn.isEnabled())

    def test_start_stop_restart_preserves_xlsx_and_releases_ports(self):
        self.start()
        first_path = Path(self.window.file_edit.text())
        laser = self.window._laser_dev
        buses = list(self.window._buses)
        self.assertFalse(self.window.file_edit.isEnabled())
        self.stop()
        first_bytes = first_path.read_bytes()
        self.assertEqual(first_path.suffix, ".xlsx")
        self.assertEqual(sheet_names(first_path), ["主站1"])
        self.assertFalse(laser.ser.is_open)
        self.assertTrue(all(not bus.ser.is_open for bus in buses))
        self.start()
        self.assertNotEqual(Path(self.window.file_edit.text()), first_path)
        self.stop()
        self.assertEqual(first_path.read_bytes(), first_bytes)

    def test_initialization_is_async_and_can_be_cancelled(self):
        entered, release = threading.Event(), threading.Event()
        original = main_v2.open_devices

        def delayed(*args):
            entered.set()
            release.wait(3)
            return original(*args)

        with patch.object(main_v2, "open_devices", side_effect=delayed):
            start = time.monotonic()
            self.window._start_monitor()
            self.assertLess(time.monotonic() - start, 0.3)
            self.assertTrue(entered.wait(1))
            self.assertFalse(self.window.start_btn.isEnabled())
            self.window._stop_monitor()
            release.set()
            self.wait_for(lambda: self.window._setup_future is None)
        self.assertIsNone(self.window.engine)
        self.assertFalse(self.window._buses)
        self.assertTrue(self.window.start_btn.isEnabled())

    def test_invalid_ports_and_empty_channel_set_fail_before_io(self):
        with patch.object(main_v2, "open_devices") as opener:
            self.window.master_rows[0][1].setCurrentText("COM11")
            self.window._start_monitor()
            self.assertFalse(opener.called)
            self.window.master_rows[0][1].setCurrentText("COM31")
            for channel in self.window.channels:
                channel.enabled = False
            self.window._start_monitor()
            self.assertFalse(opener.called)

    def test_non_xlsx_output_is_rejected_before_io(self):
        self.window.file_edit.setText(str(Path(self.temp.name) / "data.csv"))
        with patch.object(main_v2, "open_devices") as opener:
            self.window._start_monitor()
        self.assertFalse(opener.called)

    def test_serial_ports_are_dropdowns_and_refresh_keeps_selection(self):
        combos = [self.window.laser_com_edit] + [combo for _, combo in self.window.master_rows]
        self.assertTrue(all(not combo.isEditable() for combo in combos))
        self.assertEqual(main_v2.list_com_ports.call_count, 1)

        main_v2.list_com_ports.return_value = ["COM3", "COM4"]
        self.window._refresh_com_ports()

        self.assertEqual(self.window.laser_com_edit.currentText(), "COM11")
        self.assertIn("COM3", [self.window.laser_com_edit.itemText(i)
                               for i in range(self.window.laser_com_edit.count())])
        self.assertEqual(main_v2.list_com_ports.call_count, 2)

    def test_laser_tiles_layout_values_and_master_enabled_state(self):
        self.window._on_laser_params({"hours": 379, "minutes": 45,
                                      "temp_grating_act": 41.013,
                                      "temp_diode_act": 22.81,
                                      "temp_case": 30.433})
        self.assertNotIn("hours", self.window.laser_tiles)
        power1_tile = self.window.laser_tiles["pd1"][0]
        grid = power1_tile.parentWidget().layout()
        row, column, _, _ = grid.getItemPosition(grid.indexOf(power1_tile))
        self.assertEqual((row, column), (1, 0))
        self.assertEqual(self.window.laser_tiles["temp_grating_act"][0].value_label.text(), "41.013")
        self.assertEqual(self.window.laser_tiles["temp_diode_act"][0].value_label.text(), "22.810")
        self.assertEqual(self.window.laser_tiles["temp_case"][0].value_label.text(), "30.433")
        self.assertEqual(self.window.cards[9].status, "disabled")
        channel = self.window.channels[0]
        channel.enabled = False
        self.window._on_channel(channel, 2.0)
        self.assertEqual(self.window.cards[1].status, "disabled")
        self.assertEqual(self.window.cards[1].value_label.text(), "--")

    def test_laser_power_tiles_show_milliwatt_unit(self):
        labels = [label.text() for label in self.window.findChildren(main_v2.QLabel)]
        for title in ("Power1 (mW)", "Power2 (mW)", "Power (mW)"):
            self.assertIn(title, labels)

    def test_power_curve_cards_store_samples_and_open_matching_dialog(self):
        self.assertEqual(list(self.window.curve_cards), [1, 2, 3, 4])
        timestamp = datetime(2026, 9, 22, 12, 34, 56)
        powers = {ch: ch / 10 for ch in range(1, 33)}
        powers[9] = float("nan")
        self.window._on_sample(timestamp, powers)

        self.assertEqual(self.window.power_history[1][-1], (timestamp, 0.1))
        self.assertEqual(self.window.power_history[8][-1], (timestamp, 0.8))
        self.assertEqual(self.window.power_history[9][-1], (timestamp, None))
        self.assertIn("1 个采样点", self.window.curve_cards[1].count_label.text())
        self.assertTrue(all(len(history) == 1
                            for history in self.window.power_history.values()))

        with patch.object(main_v2, "PowerCurveDialog") as dialog_class:
            self.window.curve_cards[2].clicked.emit(2)
        dialog_class.assert_called_once_with(2, self.window.power_history, self.window)
        dialog_class.return_value.exec_.assert_called_once_with()

    def test_power_curve_widget_renders_eight_channel_series(self):
        timestamp = datetime(2026, 9, 22, 12, 0, 0)
        self.window._on_sample(timestamp, {ch: float(ch) for ch in range(1, 9)})
        dialog = main_v2.PowerCurveDialog(1, self.window.power_history, self.window)
        dialog.show()
        self.app.processEvents()
        self.assertEqual(dialog.chart.channels, list(range(1, 9)))
        self.assertFalse(dialog.chart.grab().isNull())
        dialog.close()

    def test_sn_mismatch_keeps_binding_and_aborts_start(self):
        self.window.mock_check.setChecked(False)
        self.window.channels[0].sn = "EXPECTED"
        original = main_v2.open_devices

        def simulated(laser_com, masters, mock, cancel, log):
            return original(laser_com, masters, True, cancel, log)

        with patch.object(main_v2, "open_devices", side_effect=simulated):
            self.window._start_monitor()
            self.wait_for(lambda: self.window._setup_future is None)
        self.assertEqual(self.window.channels[0].sn, "EXPECTED")
        self.assertIsNone(self.window.engine)
        self.assertIsNone(self.window._laser_dev)
        self.assertTrue(self.window.start_btn.isEnabled())

    def test_wavelength_write_is_async_and_close_waits_for_io(self):
        self.start()
        bus = self.window._buses[0]
        entered, release = threading.Event(), threading.Event()

        def delayed(*args):
            entered.set()
            release.wait(3)
            return True

        with patch.object(bus, "set_wavelength", side_effect=delayed):
            dialog = main_v2.ChannelDialog(self.window.channels[0], bus, self.window)
            start = time.monotonic()
            dialog._write_wavelength()
            self.assertLess(time.monotonic() - start, 0.3)
            self.assertTrue(entered.wait(1))
            self.window.close()
            self.assertTrue(self.window._lifecycle_timer.isActive())
            self.assertTrue(bus.ser.is_open)
            release.set()
            self.wait_for(lambda: not self.window._lifecycle_timer.isActive())
            self.assertFalse(bus.ser.is_open)

    def test_disabled_sn_mismatch_cannot_be_enabled_or_written_during_run(self):
        self.window.mock_check.setChecked(False)
        self.window.channels[0].sn = "EXPECTED"
        self.window.channels[0].enabled = False
        original = main_v2.open_devices

        def simulated(laser_com, masters, mock, cancel, log):
            return original(laser_com, masters, True, cancel, log)

        with patch.object(main_v2, "open_devices", side_effect=simulated):
            self.start()
        self.assertIn(1, self.window._sn_mismatches)
        bus = self.window._buses[0]
        dialog = main_v2.ChannelDialog(self.window.channels[0], bus, self.window)
        dialog.enable_check.setChecked(True)
        self.assertFalse(dialog.apply())
        self.assertFalse(self.window.channels[0].enabled)
        with patch.object(bus, "set_wavelength") as writer:
            dialog._write_wavelength()
            self.assertFalse(writer.called)
        self.stop()

    def test_open_failure_closes_partially_opened_devices(self):
        laser = main_v2.Laser780("MOCK", transport=main_v2.MockLaserSerial())
        with patch.object(main_v2, "Laser780", return_value=laser), \
                patch.object(main_v2, "OpmBus", side_effect=OSError("port in use")):
            with self.assertRaises(OSError):
                main_v2.open_devices("COM11", [(1, "COM31")], True, threading.Event(), lambda *args: None)
        self.assertFalse(laser.ser.is_open)


if __name__ == "__main__":
    unittest.main(verbosity=2)
