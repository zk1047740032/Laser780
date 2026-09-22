"""光纤-裸板780老化监控 v2 —— 串口直控版（PyQt5）

按 docs/开发提示词.md 开发：激光器、功率计全部串口直接通信（不再用
pywinauto 操控上位机），功能与 main.py 对齐（监控、CSV 记录、低功率
声光报警、报警暂停、延时自动关停、继续恢复），并支持 4 主站 × 8 路
共 32 路功率计的独立控制。

启动：python main_v2.py
打包：pyinstaller --onefile --noconsole --name laser780_v2 main_v2.py
"""

import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html import escape

from PyQt5.QtCore import Qt, QObject, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                             QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
                             QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                             QMainWindow, QMessageBox, QPushButton, QScrollArea,
                             QSpinBox, QDoubleSpinBox, QSplitter, QTextBrowser,
                             QVBoxLayout, QWidget)

import config as config_mod
import monitor
from devices.laser780 import Laser780
from devices.mock_serial import MockLaserSerial, MockOpmSerial
from devices.opm import OpmBus, OpmChannel
from theme import CARD_STATUS, COLORS, LOG_COLORS, QSS, card_style

STATE_TEXT = {
    monitor.STATE_IDLE: ("状态: 空闲", COLORS["muted"]),
    monitor.STATE_RUNNING: ("状态: 监控中...", COLORS["ok"]),
    monitor.STATE_WARNING: ("状态: 预警-已暂停采集", COLORS["error"]),
    monitor.STATE_STOPPED: ("状态: 已停止", COLORS["error"]),
    monitor.STATE_FINISHED: ("状态: 已完成", COLORS["ok"]),
}


def list_com_ports():
    try:
        from serial.tools import list_ports
        return [p.device for p in list_ports.comports()]
    except Exception:
        return []


def open_devices(laser_com, masters, mock, cancel, log):
    """在后台完成连接和扫描；取消/失败时关闭已打开的全部串口。"""
    laser, buses = None, []
    try:
        laser = Laser780(laser_com, transport=MockLaserSerial() if mock else None, log=log)
        if cancel.is_set():
            raise RuntimeError("设备初始化已取消")
        if laser.probe() is None:
            raise RuntimeError(f"激光器({laser_com})无应答，请检查串口/供电")
        for master, com in masters:
            if cancel.is_set():
                raise RuntimeError("设备初始化已取消")
            buses.append(OpmBus(master, com, transport=MockOpmSerial() if mock else None, log=log))
        with ThreadPoolExecutor(max_workers=max(1, len(buses))) as pool:
            scans = list(pool.map(lambda bus: bus.scan(), buses))
        if cancel.is_set():
            raise RuntimeError("设备初始化已取消")
        for bus, found in zip(buses, scans):
            if not found:
                raise RuntimeError(f"主站{bus.master}({bus.port})上未发现任何功率计，请检查接线/供电/地址")
        return laser, buses, scans
    except Exception:
        for bus in buses:
            bus.close()
        if laser is not None:
            laser.close()
        raise


def unused_csv_path(path):
    """重复开始时使用新文件名，历史采集记录不可被截断。"""
    base, ext = os.path.splitext(path)
    candidate = path
    suffix = 1
    while os.path.exists(candidate):
        candidate = f"{base}_{suffix}{ext or '.csv'}"
        suffix += 1
    return candidate


class EngineBridge(QObject, monitor.EngineCallbacks):
    """把引擎事件（可能来自工作线程）转成 Qt 信号投递到主线程"""
    log_sig = pyqtSignal(str, str)
    state_sig = pyqtSignal(str)
    laser_sig = pyqtSignal(object)
    channel_sig = pyqtSignal(object, object)
    stats_sig = pyqtSignal(int, int)
    warn_enter_sig = pyqtSignal(list)
    warn_countdown_sig = pyqtSignal(int)
    warn_off_sig = pyqtSignal(bool)
    warn_continue_sig = pyqtSignal()
    finished_sig = pyqtSignal(str)

    def log(self, level, msg):
        self.log_sig.emit(level, msg)

    def state_changed(self, state):
        self.state_sig.emit(state)

    def laser_params(self, params):
        self.laser_sig.emit(params)

    def channel_update(self, channel, power_mw):
        self.channel_sig.emit(channel, power_mw)

    def stats(self, data_count, elapsed_sec):
        self.stats_sig.emit(data_count, elapsed_sec)

    def warning_enter(self, low):
        self.warn_enter_sig.emit(low)

    def warning_countdown(self, remaining_sec):
        self.warn_countdown_sig.emit(remaining_sec)

    def warning_laser_off(self, ok):
        self.warn_off_sig.emit(ok)

    def warning_continue(self):
        self.warn_continue_sig.emit()

    def finished(self, reason):
        self.finished_sig.emit(reason)


class ChannelCard(QFrame):
    """32 路功率计卡片之一：通道号 + SN 尾号 + 大字号功率 + 状态着色"""
    clicked = pyqtSignal(object)

    def __init__(self, channel):
        super().__init__()
        self.channel = channel
        self.setObjectName("statusCard")
        self.setFixedHeight(96)
        self.setMinimumWidth(106)
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 6, 8, 6)
        v.setSpacing(0)
        self.ch_label = QLabel(f"CH{channel.ch}")
        self.ch_label.setStyleSheet("font-weight: bold; font-size: 12px; color: #34495E;")
        self.sn_label = QLabel("SN --")
        self.sn_label.setStyleSheet("font-size: 9px; color: #8A94A6;")
        self.value_label = QLabel("--")
        self.value_label.setAlignment(Qt.AlignCenter)
        v.addWidget(self.ch_label)
        v.addWidget(self.sn_label)
        v.addWidget(self.value_label, stretch=1)
        self.set_status("disabled" if not channel.enabled else "ok")

    def set_status(self, status):
        self.status = status
        self.setStyleSheet(card_style(status))
        c = CARD_STATUS[status]
        self.value_label.setStyleSheet(
            f"font-size: 17px; font-weight: bold; color: {c['value']};")

    def set_value(self, power_mw):
        self.value_label.setText("--" if power_mw is None else f"{power_mw:.3f}")

    def refresh(self):
        c = self.channel
        self.sn_label.setText(f"SN {c.sn[-7:] if c.sn else '--'}")
        self.set_value(c.power_mw if c.online and c.enabled else None)
        self.set_status("disabled" if not c.enabled else "offline" if not c.online else "ok")

    def mousePressEvent(self, event):
        self.clicked.emit(self.channel)


class LaserTile(QFrame):
    """激光器单参数显示卡片"""

    def __init__(self, name, unit=""):
        super().__init__()
        self.setObjectName("laserTile")
        self.setStyleSheet(
            "QFrame#laserTile { background: #FFFFFF; border: 1px solid #E3E7EC;"
            " border-radius: 8px; }"
            "QFrame#laserTile QLabel { background: transparent; border: none; }")
        self.setFixedHeight(64)
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 6, 8, 6)
        v.setSpacing(2)
        name_label = QLabel(name + (f" ({unit})" if unit else ""))
        name_label.setStyleSheet("font-size: 11px; color: #8A94A6;")
        self.value_label = QLabel("--")
        self.value_label.setStyleSheet("font-size: 17px; font-weight: bold; color: #2C3E50;")
        v.addWidget(name_label)
        v.addWidget(self.value_label)

    def set_value(self, value, fmt=None):
        if value is None:
            self.value_label.setText("--")
        else:
            self.value_label.setText(fmt(value) if fmt else str(value))


class ChannelDialog(QDialog):
    """单路设置：启用、阈值覆盖、波长写入"""

    def __init__(self, channel, bus, parent=None):
        super().__init__(parent)
        self.channel = channel
        self.bus = bus
        self.setWindowTitle(f"CH{channel.ch} 设置")
        self.setMinimumWidth(320)
        layout = QVBoxLayout(self)

        info = QFormLayout()
        info.addRow("主站 / 地址:", QLabel(f"主站{channel.master} / 地址{channel.addr}"))
        info.addRow("SN:", QLabel(channel.sn or "未登记"))
        self.power_label = QLabel("--" if channel.power_mw is None
                                  else f"{channel.power_mw:.3f} mW")
        info.addRow("当前功率:", self.power_label)
        layout.addLayout(info)

        self.enable_check = QCheckBox("启用该通道（参与轮询、记录与报警）")
        self.enable_check.setChecked(channel.enabled)
        layout.addWidget(self.enable_check)

        thr_box = QGroupBox("报警阈值覆盖")
        thr_layout = QVBoxLayout(thr_box)
        self.thr_check = QCheckBox("覆盖全局阈值 (mW)")
        self.thr_check.setChecked(channel.threshold_mw is not None)
        self.thr_spin = QDoubleSpinBox()
        self.thr_spin.setRange(0.01, 1000.0)
        self.thr_spin.setDecimals(3)
        self.thr_spin.setSingleStep(0.01)
        self.thr_spin.setValue(channel.threshold_mw if channel.threshold_mw is not None else 0.1)
        thr_layout.addWidget(self.thr_check)
        thr_layout.addWidget(self.thr_spin)
        layout.addWidget(thr_box)

        wl_box = QGroupBox("波长设置（写入功率计寄存器 0x28，掉电保存）")
        wl_layout = QHBoxLayout(wl_box)
        self.wl_spin = QSpinBox()
        self.wl_spin.setRange(350, 1100)
        self.wl_spin.setValue(780)
        self.wl_btn = QPushButton("写入波长")
        self.wl_btn.clicked.connect(self._write_wavelength)
        wl_layout.addWidget(self.wl_spin)
        wl_layout.addWidget(self.wl_btn)
        layout.addWidget(wl_box)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._write_future = None
        self._write_timer = QTimer(self)
        self._write_timer.setInterval(50)
        self._write_timer.timeout.connect(self._finish_wavelength)

    def _write_wavelength(self):
        if self._write_future is not None:
            return
        if self.channel.ch in self.parent()._sn_mismatches:
            QMessageBox.warning(self, "SN 不匹配", "该通道的功率计与登记 SN 不一致，请先核对设备和绑定")
            return
        if self.bus is None or self.bus not in self.parent()._buses:
            QMessageBox.warning(self, "提示", "该主站尚未连接（先开始一次监控或检查主站启用）")
            return
        self._write_nm = self.wl_spin.value()
        self.wl_btn.setEnabled(False)
        self.wl_spin.setEnabled(False)
        self._write_future = self.parent().submit_device_io(
            self.bus.set_wavelength, self.channel.addr, self._write_nm)
        self._write_timer.start()

    def _finish_wavelength(self):
        if self._write_future is None or not self._write_future.done():
            return
        try:
            ok = self._write_future.result()
        except Exception:
            ok = False
        self._write_future = None
        self._write_timer.stop()
        self.wl_btn.setEnabled(True)
        self.wl_spin.setEnabled(True)
        if self.parent()._closing:
            self.reject()
        elif ok:
            QMessageBox.information(self, "成功", f"CH{self.channel.ch} 波长已写入 {self._write_nm} nm")
        else:
            QMessageBox.critical(self, "失败", "波长写入失败，请检查通信")

    def done(self, result):
        if self._write_future is None:
            super().done(result)

    def apply(self):
        c = self.channel
        if self.enable_check.isChecked() and c.ch in self.parent()._sn_mismatches:
            QMessageBox.warning(self, "SN 不匹配", "无法启用该通道：请停止监控并核对设备和绑定后重试")
            return False
        c.enabled = self.enable_check.isChecked()
        c.threshold_mw = self.thr_spin.value() if self.thr_check.isChecked() else None
        return True


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("光纤-裸板780老化监控 v2")
        avail = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1430, avail.width() - 40), min(980, avail.height() - 60))

        self.bridge = EngineBridge()
        self._connect_bridge()

        self.engine = None
        self._laser_dev = None
        self._buses = []
        self._low_set = set()
        self._sn_mismatches = set()
        self._starting = False
        self._stopping = False
        self._closing = False
        self._setup_future = None
        self._setup_cancel = threading.Event()
        self._io_pool = ThreadPoolExecutor(max_workers=1)
        self._device_futures = []
        self._finish_reason = None

        self._load_config_to_models()
        self._build_ui()
        for check, _ in self.master_rows:
            check.toggled.connect(self._refresh_cards)
        self.threshold_spin.valueChanged.connect(self._refresh_cards)
        self._log("SYSTEM", "程序已初始化（v2 串口直控版）")
        self._log("INFO", "设置参数后点击开始监控；无硬件可勾选“模拟模式”体验完整流程")
        cfg, note = config_mod.load()
        if note:
            self._log("SYSTEM" if note.startswith("已加载") else "WARNING", note)
        self._lifecycle_timer = QTimer(self)
        self._lifecycle_timer.setInterval(50)
        self._lifecycle_timer.timeout.connect(self._poll_lifecycle)
        self._lifecycle_timer.start()
        self._refresh_cards()

    # ---------- 配置与通道模型 ----------
    def _load_config_to_models(self):
        self.config_data, _ = config_mod.load()
        c = self.config_data
        self.channels = []
        for m in range(4):
            for a in range(1, 9):
                self.channels.append(OpmChannel(m + 1, a))
        for entry in c["channels"]:
            ch = self.channels[entry["ch"] - 1]
            ch.enabled = entry.get("enabled", True)
            ch.sn = entry.get("sn")
            ch.threshold_mw = entry.get("threshold_mw")

    # ---------- UI 构建 ----------
    def _build_ui(self):
        splitter = QSplitter(Qt.Horizontal)
        self.setCentralWidget(splitter)

        left = self._build_left_panel()
        splitter.addWidget(left)
        right = self._build_right_panel()
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([400, 1160])

    def _build_left_panel(self):
        content = QWidget()
        content.setObjectName("pagePanel")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 10, 4, 10)

        file_box = QGroupBox("文件设置")
        file_layout = QVBoxLayout(file_box)
        self.file_edit = QLineEdit()
        default_dir = self.config_data.get("csv_last_dir") or os.getcwd()
        self.file_edit.setText(os.path.join(
            default_dir, f"laser_power_data_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"))
        file_row = QHBoxLayout()
        file_row.addWidget(self.file_edit)
        self.browse_btn = QPushButton("浏览")
        self.browse_btn.clicked.connect(self._browse_file)
        file_row.addWidget(self.browse_btn)
        file_layout.addLayout(file_row)
        layout.addWidget(file_box)

        conn_box = QGroupBox("连接设置")
        conn_layout = QGridLayout(conn_box)
        conn_layout.setHorizontalSpacing(8)
        conn_layout.setVerticalSpacing(8)

        conn_layout.addWidget(QLabel("激光器串口:"), 0, 0)
        self.laser_com_edit = QComboBox()
        self.laser_com_edit.setEditable(True)
        self.laser_com_edit.addItems(list_com_ports())
        self.laser_com_edit.setCurrentText(self.config_data["laser_com"])
        conn_layout.addWidget(self.laser_com_edit, 0, 1)

        self.master_rows = []
        for i in range(4):
            check = QCheckBox(f"主站{i + 1}")
            check.setChecked(self.config_data["masters"][i].get("enabled", False))
            combo = QComboBox()
            combo.setEditable(True)
            combo.addItems(list_com_ports())
            combo.setCurrentText(self.config_data["masters"][i].get("com", ""))
            conn_layout.addWidget(check, i + 1, 0)
            conn_layout.addWidget(combo, i + 1, 1)
            self.master_rows.append((check, combo))

        self.mock_check = QCheckBox("模拟模式（无硬件联调）")
        self.mock_check.setChecked(self.config_data.get("mock_mode", False))
        conn_layout.addWidget(self.mock_check, 5, 0, 1, 2)
        layout.addWidget(conn_box)

        param_box = QGroupBox("监控参数")
        param_layout = QGridLayout(param_box)
        param_layout.addWidget(QLabel("运行时长 (小时):"), 0, 0)
        self.runtime_spin = QSpinBox()
        self.runtime_spin.setRange(1, 168)
        self.runtime_spin.setValue(self.config_data["runtime_hours"])
        param_layout.addWidget(self.runtime_spin, 0, 1)
        param_layout.addWidget(QLabel("采集间隔 (秒):"), 1, 0)
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 60)
        self.interval_spin.setValue(self.config_data["interval_seconds"])
        param_layout.addWidget(self.interval_spin, 1, 1)
        layout.addWidget(param_box)

        warn_box = QGroupBox("预警设置")
        warn_layout = QGridLayout(warn_box)
        warn_layout.addWidget(QLabel("预警延迟关闭 (分):"), 0, 0)
        self.delay_spin = QSpinBox()
        self.delay_spin.setRange(1, 60)
        self.delay_spin.setValue(self.config_data["warning_delay_minutes"])
        warn_layout.addWidget(self.delay_spin, 0, 1)
        warn_layout.addWidget(QLabel("报警阈值 (mW):"), 1, 0)
        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(0.01, 10.0)
        self.threshold_spin.setDecimals(3)
        self.threshold_spin.setSingleStep(0.01)
        self.threshold_spin.setValue(self.config_data["alarm_threshold"])
        warn_layout.addWidget(self.threshold_spin, 1, 1)
        warn_layout.addWidget(QLabel("预警状态:"), 2, 0)
        self.warn_label = QLabel("状态正常")
        self.warn_label.setAlignment(Qt.AlignCenter)
        self._set_warn_label("状态正常", COLORS["ok"])
        warn_layout.addWidget(self.warn_label, 2, 1)
        layout.addWidget(warn_box)

        btn_row = QHBoxLayout()
        self.start_btn = QPushButton("开始监控")
        self.start_btn.setObjectName("startButton")
        self.start_btn.clicked.connect(self._start_monitor)
        self.continue_btn = QPushButton("继续")
        self.continue_btn.setEnabled(False)
        self.continue_btn.clicked.connect(self._continue_monitor)
        self.stop_btn = QPushButton("停止监控")
        self.stop_btn.setObjectName("stopButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_monitor)
        self.save_btn = QPushButton("保存参数")
        self.save_btn.clicked.connect(self._save_config)
        for b in (self.start_btn, self.continue_btn, self.stop_btn, self.save_btn):
            btn_row.addWidget(b)
        layout.addLayout(btn_row)

        status_box = QGroupBox("状态信息")
        status_layout = QVBoxLayout(status_box)
        self.status_label = QLabel("状态: 空闲")
        self.status_label.setStyleSheet(f"color: {COLORS['muted']}; font-weight: bold;")
        self.count_label = QLabel("已采集: 0 条数据")
        self.elapsed_label = QLabel("已运行: 0 秒")
        status_layout.addWidget(self.status_label)
        status_layout.addWidget(self.count_label)
        status_layout.addWidget(self.elapsed_label)
        layout.addWidget(status_box)

        layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(420)
        return scroll

    def _build_right_panel(self):
        panel = QWidget()
        panel.setObjectName("pagePanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(4, 10, 10, 10)

        laser_box = QGroupBox("激光器实时数据")
        laser_grid = QGridLayout(laser_box)
        laser_grid.setSpacing(8)
        self.laser_tiles = {}
        tiles = [
            ("current_act", "电流1", "mA", None),
            ("current_backup_act", "电流2", "mA", None),
            ("temp_grating_act", "温度", "℃", lambda v: f"{v:.3f}"),
            ("temp_diode_act", "二极管1温度", "℃", lambda v: f"{v:.3f}"),
            ("pd1", "Power1", "mW", None),
            ("pd2", "Power2", "mW", None),
            ("power_pd", "Power", "mW", None),
            ("temp_case", "箱温度", "℃", lambda v: f"{v:.3f}"),
            ("hours", "累计运行", "", None),
        ]
        for i, (key, name, unit, fmt) in enumerate(tiles):
            tile = LaserTile(name, unit)
            self.laser_tiles[key] = (tile, fmt)
            laser_grid.addWidget(tile, i // 5, i % 5)
        laser_grid.setColumnStretch(5, 1)
        layout.addWidget(laser_box)

        ch_box = QGroupBox("功率计通道（行 = 主站，列 = 地址 1~8；点击卡片设置单路）")
        ch_grid = QGridLayout(ch_box)
        ch_grid.setSpacing(8)
        self.cards = {}
        self.master_labels = []
        for m in range(4):
            label = QLabel(f"主站{m + 1}\n{self.config_data['masters'][m].get('com', '')}")
            label.setAlignment(Qt.AlignCenter)
            label.setStyleSheet("color: #8A94A6; font-size: 11px;")
            ch_grid.addWidget(label, m, 0)
            self.master_labels.append(label)
            for a in range(8):
                channel = self.channels[m * 8 + a]
                card = ChannelCard(channel)
                card.clicked.connect(self._open_channel_dialog)
                ch_grid.addWidget(card, m, a + 1)
                self.cards[channel.ch] = card
        ch_grid.setColumnStretch(8, 1)
        layout.addWidget(ch_box)

        self.log_view = QTextBrowser()
        self.log_view.setObjectName("logView")
        self.log_view.setOpenExternalLinks(False)
        self.log_view.document().setMaximumBlockCount(2000)
        layout.addWidget(self.log_view, stretch=1)
        return panel

    # ---------- 信号连接 ----------
    def _connect_bridge(self):
        self.bridge.log_sig.connect(self._on_log)
        self.bridge.state_sig.connect(self._on_state)
        self.bridge.laser_sig.connect(self._on_laser_params)
        self.bridge.channel_sig.connect(self._on_channel)
        self.bridge.stats_sig.connect(self._on_stats)
        self.bridge.warn_enter_sig.connect(self._on_warn_enter)
        self.bridge.warn_countdown_sig.connect(self._on_warn_countdown)
        self.bridge.warn_off_sig.connect(self._on_warn_off)
        self.bridge.warn_continue_sig.connect(self._on_warn_continue)
        self.bridge.finished_sig.connect(self._on_finished)

    # ---------- 日志 ----------
    def _tlog(self, level, msg):
        self.bridge.log_sig.emit(level, msg)

    def _log(self, level, msg):
        self._on_log(level, msg)

    def _on_log(self, level, msg):
        ts = datetime.now().strftime("%H:%M:%S")
        color = LOG_COLORS.get(level, COLORS["text"])
        self.log_view.append(
            f'<span style="color:{color}">[{ts}] [{level}] {escape(msg)}</span>')

    # ---------- 开始 / 停止 / 继续 ----------
    def _start_monitor(self):
        if (self._starting or self._stopping or self._closing
                or self.engine is not None and self.engine.is_alive()):
            return
        csv_path = self.file_edit.text().strip()
        if not csv_path:
            QMessageBox.critical(self, "错误", "请填写数据保存文件路径")
            return
        csv_path = os.path.abspath(csv_path)
        if not os.path.isdir(os.path.dirname(csv_path)) or os.path.isdir(csv_path):
            QMessageBox.critical(self, "错误", "保存目录不存在，或保存路径指向目录")
            return

        mock = self.mock_check.isChecked()
        laser_com = self.laser_com_edit.currentText().strip()
        enabled_masters = []
        for i, (check, combo) in enumerate(self.master_rows):
            if check.isChecked():
                enabled_masters.append((i + 1, combo.currentText().strip()))
        if not enabled_masters or not any(c.enabled and any(
                c.master == master for master, _ in enabled_masters) for c in self.channels):
            QMessageBox.critical(self, "错误", "请至少启用一个主站及其下的一个功率计通道")
            return
        ports = [laser_com] + [com for _, com in enabled_masters]
        if any(not port for port in ports) or len({p.casefold() for p in ports}) != len(ports):
            QMessageBox.critical(self, "错误", "启用设备的串口不能为空或重复")
            return

        csv_path = unused_csv_path(csv_path)
        self.file_edit.setText(csv_path)
        self._pending_settings = dict(
            csv_path=csv_path, mock=mock, runtime_hours=self.runtime_spin.value(),
            interval_seconds=self.interval_spin.value(),
            warning_delay_minutes=self.delay_spin.value(),
            alarm_threshold_mw=self.threshold_spin.value())
        self._starting = True
        self._setup_cancel.clear()
        self._low_set.clear()
        self._sn_mismatches.clear()
        self._set_warn_label("状态正常", COLORS["ok"])
        self._on_stats(0, 0)
        self._on_laser_params(None)
        for channel in self.channels:
            channel.online = False
            channel.power_mw = None
            channel.fail_streak = 0
        self._refresh_cards()
        self._set_controls_busy(True)
        self.status_label.setText("状态: 正在连接与自检...")
        self._log("INFO", "正在初始化设备连接...")
        self._setup_future = self._io_pool.submit(
            open_devices, laser_com, enabled_masters, mock, self._setup_cancel, self._tlog)

    def _finish_setup(self):
        future, self._setup_future = self._setup_future, None
        self._starting = False
        try:
            laser, buses, scans = future.result()
        except Exception as e:
            self._log("WARNING" if self._setup_cancel.is_set() else "ERROR", str(e))
            self._stopping = False
            self._set_controls_busy(False)
            self._on_state(monitor.STATE_STOPPED)
            return
        self._laser_dev, self._buses = laser, buses
        if self._closing or self._setup_cancel.is_set():
            self._close_devices()
            self._stopping = False
            self._set_controls_busy(False)
            self._on_state(monitor.STATE_STOPPED)
            return
        settings = self._pending_settings
        mock = settings["mock"]
        adopted = False
        mismatch = False
        for bus, found in zip(buses, scans):
            bus.channels = self.channels[(bus.master - 1) * 8:bus.master * 8]
            for ch in bus.channels:
                sn = found.get(ch.addr)
                if sn is None:
                    if ch.enabled:
                        ch.online = False
                        self._log("WARNING",
                                  f"CH{ch.ch} 未应答(SN {ch.sn})——检查接线/供电")
                elif mock:
                    pass   # 模拟模式不改 SN 绑定，避免假 SN 落盘
                elif ch.sn and ch.sn != sn:
                    self._sn_mismatches.add(ch.ch)
                    mismatch = mismatch or ch.enabled
                    self._log("ERROR", f"CH{ch.ch} SN 不匹配: 登记 {ch.sn}，实测 {sn}；请检查表位和绑定配置")
            found_str = ", ".join(f"{a}:{s}" for a, s in sorted(found.items()))
            self._log("SUCCESS", f"主站{bus.master}({bus.port}) 在线: {found_str}")
        if mismatch:
            self._log("ERROR", "自检失败：启用通道存在 SN 不匹配，未开始监控，保留原绑定")
            self._close_devices()
            self._set_controls_busy(False)
            self._on_state(monitor.STATE_STOPPED)
            return
        if not mock:
            for bus, found in zip(buses, scans):
                for ch in bus.channels:
                    if not ch.sn and found.get(ch.addr):
                        ch.sn = found[ch.addr]
                        adopted = True
                        self._log("SUCCESS", f"CH{ch.ch} 学习到 SN {ch.sn}")
        if adopted and not mock:
            self._save_config(silent=True)

        self._refresh_cards()
        try:
            self.engine = monitor.MonitorEngine(
                laser, buses, self.channels, settings["csv_path"],
                runtime_hours=settings["runtime_hours"],
                interval_seconds=settings["interval_seconds"],
                warning_delay_minutes=settings["warning_delay_minutes"],
                alarm_threshold_mw=settings["alarm_threshold_mw"], callbacks=self.bridge)
            if not self.engine.start():
                raise RuntimeError("监控线程未能启动")
        except Exception as exc:
            self._close_devices()
            self._set_controls_busy(False)
            self._on_state(monitor.STATE_STOPPED)
            self._log("ERROR", f"无法启动监控: {exc}")
            return
        self._log("SUCCESS", f"开始监控（运行 {settings['runtime_hours']}h，"
                  f"间隔 {settings['interval_seconds']}s，{len(buses)} 个主站）")
        self._log("INFO", f"数据将保存至: {settings['csv_path']}")

    def _continue_monitor(self):
        if self.engine is not None:
            self.engine.continue_monitor()

    def _stop_monitor(self):
        if self._starting:
            self._setup_cancel.set()
        self._stopping = True
        self.stop_btn.setEnabled(False)
        self.continue_btn.setEnabled(False)
        self.status_label.setText("状态: 正在停止...")
        if self.engine is not None:
            self._log("WARNING", "正在停止监控...")
            self.engine.stop_monitor()

    def _set_controls_busy(self, busy):
        for widget in (self.file_edit, self.browse_btn, self.laser_com_edit, self.mock_check,
                       self.runtime_spin, self.interval_spin, self.delay_spin, self.threshold_spin):
            widget.setEnabled(not busy and not self._closing)
        for check, combo in self.master_rows:
            check.setEnabled(not busy and not self._closing)
            combo.setEnabled(not busy and not self._closing)
        self.start_btn.setEnabled(not busy and not self._closing)
        self.stop_btn.setEnabled(busy and not self._stopping and not self._closing)
        self.continue_btn.setEnabled(False)

    def submit_device_io(self, function, *args):
        future = self._io_pool.submit(function, *args)
        self._device_futures.append(future)
        return future

    def _poll_lifecycle(self):
        self._device_futures = [future for future in self._device_futures if not future.done()]
        if self._setup_future is not None and self._setup_future.done():
            self._finish_setup()
        alive = self.engine is not None and self.engine.is_alive()
        if self._finish_reason is not None and not alive and not self._device_futures:
            self._close_devices()
            self._stopping = False
            self._finish_reason = None
            self._set_controls_busy(False)
            self._on_state(self.engine.state)
        if self._closing and not alive and self._setup_future is None and not self._device_futures:
            self.close()

    def _close_devices(self):
        for bus in self._buses:
            bus.close()
        self._buses = []
        self._sn_mismatches.clear()
        if self._laser_dev is not None:
            self._laser_dev.close()
            self._laser_dev = None
        for channel in self.channels:
            channel.online = False
            channel.power_mw = None
        self._refresh_cards()

    # ---------- 引擎事件 ----------
    def _on_state(self, state):
        text, color = STATE_TEXT.get(state, ("状态: " + state, COLORS["muted"]))
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {color}; font-weight: bold;")
        active = state in (monitor.STATE_RUNNING, monitor.STATE_WARNING)
        retiring = (self._stopping or self._closing or self._starting
                    or self.engine is not None and self.engine.is_alive())
        self.start_btn.setEnabled(not active and not retiring and not self._buses)
        self.stop_btn.setEnabled(active and not self._stopping and not self._closing)
        self.continue_btn.setEnabled(state == monitor.STATE_WARNING
                                    and not self._stopping and not self._closing)
        if self._stopping or self._closing:
            self.status_label.setText("状态: 正在停止并释放设备...")

    def _on_laser_params(self, params):
        for key, (tile, fmt) in self.laser_tiles.items():
            value = None if params is None else params.get(key)
            if key == "hours" and value is not None:
                value = f"{value}h{params.get('minutes', 0):02d}m"
            tile.set_value(value, fmt)

    def _refresh_cards(self):
        for channel in self.channels:
            self.cards[channel.ch].refresh()
            self._on_channel(channel, channel.power_mw if channel.online else None)

    def _on_channel(self, channel, power_mw):
        card = self.cards.get(channel.ch)
        if card is None:
            return
        master_enabled = self.master_rows[channel.master - 1][0].isChecked()
        card.set_value(power_mw if channel.enabled and master_enabled else None)
        if not channel.enabled or not master_enabled:
            card.set_status("disabled")
        elif power_mw is None:
            card.set_status("offline")
        else:
            threshold = (self.threshold_spin.value() if channel.threshold_mw is None
                         else channel.threshold_mw)
            card.set_status("alarm" if power_mw < threshold else "ok")

    def _on_stats(self, data_count, elapsed_sec):
        self.count_label.setText(f"已采集: {data_count} 条数据")
        self.elapsed_label.setText(f"已运行: {elapsed_sec} 秒")

    def _set_warn_label(self, text, color):
        self.warn_label.setText(text)
        self.warn_label.setStyleSheet(
            f"background: {color}; color: white; border-radius: 6px; padding: 4px;"
            " font-weight: bold;")

    def _on_warn_enter(self, low):
        self._low_set = set(low)
        self._set_warn_label("功率异常！", COLORS["error"])
        for ch_num, card in self.cards.items():
            if ch_num in self._low_set and card.channel.enabled:
                card.set_status("alarm" if card.channel.online else "offline")

    def _on_warn_countdown(self, remaining_sec):
        self._set_warn_label(f"等待关闭({remaining_sec}秒)", COLORS["warning"])

    def _on_warn_off(self, ok):
        if ok:
            self._set_warn_label("已关闭激光器", COLORS["error"])
        else:
            self._set_warn_label("关闭失败！重试中", COLORS["error"])

    def _on_warn_continue(self):
        self._low_set = set()
        self._set_warn_label("状态正常", COLORS["ok"])
        self._log("SUCCESS", "报警已解除，监控已恢复")
        self._refresh_cards()

    def _on_finished(self, reason):
        if reason == "runtime_reached":
            self._log("SUCCESS", "达到设定运行时长，监控任务完成")
        elif reason == "stopped":
            self._log("SYSTEM", "监控已停止")
        else:
            self._log("ERROR", "监控因异常结束，请查看日志")
        self._finish_reason = reason
        self.start_btn.setEnabled(False)

    # ---------- 单路设置 ----------
    def _open_channel_dialog(self, channel):
        if self._starting or self._stopping or self._closing:
            return
        bus = next((b for b in self._buses if b.master == channel.master), None)
        dlg = ChannelDialog(channel, bus, self)
        if dlg.exec_() and dlg.apply():
            if not channel.enabled:
                channel.power_mw = None
                channel.online = False
            self._refresh_cards()
            self._log("SYSTEM",
                      f"CH{channel.ch}: 启用={channel.enabled}, "
                      f"阈值={'全局' if channel.threshold_mw is None else channel.threshold_mw}")

    # ---------- 配置保存 / 浏览 ----------
    def _browse_file(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "选择保存文件", self.file_edit.text() or "",
            "CSV 文件 (*.csv);;所有文件 (*.*)")
        if path:
            self.file_edit.setText(path)

    def _save_config(self, silent=False):
        cfg = {
            "laser_com": self.laser_com_edit.currentText().strip(),
            "masters": [{"com": combo.currentText().strip(), "enabled": check.isChecked()}
                        for check, combo in self.master_rows],
            "channels": [{"ch": c.ch, "enabled": c.enabled, "sn": c.sn,
                          "threshold_mw": c.threshold_mw} for c in self.channels],
            "runtime_hours": self.runtime_spin.value(),
            "interval_seconds": self.interval_spin.value(),
            "warning_delay_minutes": self.delay_spin.value(),
            "alarm_threshold": self.threshold_spin.value(),
            "csv_last_dir": os.path.dirname(self.file_edit.text().strip()) or "",
            "mock_mode": self.mock_check.isChecked(),
        }
        try:
            config_mod.save(config_mod.config_path(), cfg)
            for i, label in enumerate(self.master_labels):
                label.setText(f"主站{i + 1}\n{cfg['masters'][i]['com']}")
            if not silent:
                self._log("SUCCESS", "参数已保存到 config.json")
        except Exception as e:
            self._log("ERROR", f"保存参数失败: {e}")

    # ---------- 关闭 ----------
    def closeEvent(self, event):
        self._closing = True
        self._setup_cancel.set()
        self._set_controls_busy(True)
        if self.engine is not None and self.engine.is_alive():
            self.engine.stop_monitor()
        if (self._setup_future is not None or any(not future.done() for future in self._device_futures)
                or self.engine is not None and self.engine.is_alive()):
            self.status_label.setText("状态: 正在停止并释放设备...")
            event.ignore()
            return
        for dialog in self.findChildren(ChannelDialog):
            if dialog._write_future is not None and dialog._write_future.done():
                dialog._finish_wavelength()
            dialog.reject()
        self._close_devices()
        self._lifecycle_timer.stop()
        self._io_pool.shutdown(wait=False)
        event.accept()


def main():
    # 多显示器/高DPI：进程声明 Per-Monitor DPI 感知 + Qt 启用高DPI缩放，
    # 缩放系数按 PassThrough 精确传递（125%/150% 副屏不发虚、控件不变形）
    try:
        from ctypes import windll
        try:
            windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            windll.user32.SetProcessDPIAware()
    except Exception:
        pass
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    try:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except AttributeError:
        pass
    app = QApplication(sys.argv)
    app.setStyleSheet(QSS)
    win = MainWindow()
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
