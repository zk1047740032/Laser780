"""全局 QSS 与配色（浅色简洁现代）"""

COLORS = {
    "bg": "#F4F6F9",
    "card": "#FFFFFF",
    "border": "#E3E7EC",
    "text": "#2C3E50",
    "muted": "#8A94A6",
    "accent": "#2D6CDF",
    "ok": "#27AE60",
    "warning": "#E67E22",
    "error": "#E74C3C",
}

LOG_COLORS = {
    "INFO": COLORS["text"],
    "WARNING": COLORS["warning"],
    "ERROR": COLORS["error"],
    "SUCCESS": COLORS["ok"],
    "SYSTEM": COLORS["accent"],
}

# 通道卡片状态配色
CARD_STATUS = {
    "ok":       {"bg": "#FFFFFF", "border": "#D9E7DE", "strip": "#27AE60", "value": "#1E8449"},
    "alarm":    {"bg": "#FDF2F0", "border": "#F5C6CB", "strip": "#E74C3C", "value": "#C0392B"},
    "offline":  {"bg": "#FEF6EC", "border": "#F5D9B8", "strip": "#E67E22", "value": "#B9770E"},
    "disabled": {"bg": "#F4F6F8", "border": "#E3E7EC", "strip": "#BDC3C7", "value": "#95A5A6"},
}

QSS = """
* { font-family: "Microsoft YaHei"; }
QMainWindow, QDialog { background: %(bg)s; }
QWidget { color: %(text)s; font-size: 13px; }
QWidget#pagePanel { background: %(bg)s; }
QScrollArea { border: none; background: %(bg)s; }
QGroupBox {
    background: %(card)s; border: 1px solid %(border)s; border-radius: 10px;
    margin-top: 26px; padding: 12px; font-size: 13px;
}
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 4px; padding: 0 2px 6px 2px; background: transparent;
    color: #34495E; font-weight: bold; font-size: 14px;
}
QPushButton {
    background: %(card)s; border: 1px solid #CBD2DC; border-radius: 6px;
    padding: 6px 16px; font-weight: bold;
}
QPushButton:hover { border-color: %(accent)s; color: %(accent)s; }
QPushButton:disabled { color: #BDC3C7; border-color: #ECEFF3; background: #F7F9FB; }
QPushButton#startButton { background: %(accent)s; color: white; border: none; }
QPushButton#startButton:hover { background: #1F5BC0; color: white; }
QPushButton#stopButton { background: #FDEDEC; border-color: #F5C6CB; color: #C0392B; }
QPushButton#stopButton:hover { background: #F9D7DA; color: #922B21; }
QPushButton#stopButton:disabled { background: #F7F9FB; border-color: #ECEFF3; color: #BDC3C7; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: %(card)s; border: 1px solid #CBD2DC; border-radius: 6px;
    padding: 4px 8px; min-height: 20px; selection-background-color: %(accent)s;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: %(accent)s; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {
    color: #BDC3C7; border-color: #ECEFF3;
}
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: white; border: 1px solid %(border)s; selection-background-color: #EAF1FD;
}
QCheckBox { spacing: 6px; background: transparent; }
QTextBrowser#logView {
    background: %(card)s; border: 1px solid %(border)s; border-radius: 10px;
    padding: 6px; font-family: "Consolas", "Microsoft YaHei"; font-size: 12px;
}
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #D5DAE1; border-radius: 5px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #C3CAD3; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSplitter::handle { background: transparent; }
""" % COLORS


def card_style(status):
    c = CARD_STATUS[status]
    return (
        "QFrame#statusCard { background: %(bg)s; border: 1px solid %(border)s;"
        " border-left: 4px solid %(strip)s; border-radius: 8px; }"
    ) % c
