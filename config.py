"""v2 配置读写：config.json 与 v1 字段共存（保存时保留未知键）"""

import json
import math
import os
import sys
import tempfile

DEFAULT_LASER_COM = "COM11"
DEFAULT_MASTER_COMS = ["COM31", "COM32", "COM33", "COM34"]

V2_KEYS = ("laser_com", "masters", "channels", "runtime_hours", "interval_seconds",
           "warning_delay_minutes", "alarm_threshold", "csv_last_dir", "mock_mode")


def config_path():
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "config.json")


def default_config():
    return {
        "laser_com": DEFAULT_LASER_COM,
        "masters": [{"com": DEFAULT_MASTER_COMS[i], "enabled": i == 0} for i in range(4)],
        "channels": [{"ch": i + 1, "enabled": True, "sn": None, "threshold_mw": None}
                     for i in range(32)],
        "runtime_hours": 24,
        "interval_seconds": 1,
        "warning_delay_minutes": 10,
        "alarm_threshold": 0.1,
        "csv_last_dir": "",
        "mock_mode": False,
    }


def load(path=None):
    """返回 (config, 提示信息)。文件不存在/损坏时返回默认值并给出提示"""
    path = path or config_path()
    cfg = default_config()
    if not os.path.exists(path):
        return cfg, None
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except Exception as e:
        return cfg, f"加载 config.json 失败: {e}"
    if not isinstance(data, dict):
        return cfg, "加载 config.json 失败: 顶层必须为 JSON 对象，已使用默认配置"
    cfg, invalid = _normalize(data)
    if invalid:
        return cfg, "config.json 中无效配置已恢复默认值: " + ", ".join(invalid)
    return cfg, "已加载 config.json"


def _number(value, low, high, integer=False):
    return (type(value) in (int, float) and low <= value <= high
            and math.isfinite(value) and (not integer or int(value) == value))


def _normalize(data):
    """逐字段校验，避免损坏的通道编号、类型和非有限数字进入界面/报警逻辑。"""
    cfg = default_config()
    invalid = []
    ranges = {"runtime_hours": (1, 168), "interval_seconds": (1, 60),
              "warning_delay_minutes": (1, 60)}
    for key, default in cfg.items():
        if key not in data:
            continue
        val = data[key]
        if key == "masters":
            if not isinstance(val, list) or len(val) != 4:
                invalid.append(key)
                continue
            for i, entry in enumerate(val):
                if not isinstance(entry, dict):
                    invalid.append(f"masters[{i}]")
                    continue
                for field, value in entry.items():
                    if field not in ("com", "enabled"):
                        continue
                    ok = (type(value) is bool if field == "enabled" else
                          isinstance(value, str) and bool(value.strip()))
                    if ok:
                        cfg[key][i][field] = value.strip() if field == "com" else value
                    else:
                        invalid.append(f"masters[{i}].{field}")
            continue
        elif key == "channels":
            if not isinstance(val, list):
                invalid.append(key)
                continue
            seen = set()
            for i, entry in enumerate(val):
                if (not isinstance(entry, dict) or type(entry.get("ch")) is not int
                        or not 1 <= entry["ch"] <= 32 or entry["ch"] in seen):
                    invalid.append(f"channels[{i}]")
                    continue
                seen.add(entry["ch"])
                dest = cfg[key][entry["ch"] - 1]
                for field in ("enabled", "sn", "threshold_mw"):
                    if field not in entry:
                        continue
                    value = entry[field]
                    if field == "enabled":
                        ok = type(value) is bool
                    elif field == "sn":
                        ok = value is None or isinstance(value, str)
                    else:
                        ok = value is None or _number(value, 0.01, 1000.0)
                    if ok:
                        dest[field] = value
                    else:
                        invalid.append(f"channels[{i}].{field}")
            continue
        elif key in ranges:
            ok = _number(val, *ranges[key], integer=True)
            if ok:
                val = int(val)
        elif key == "alarm_threshold":
            ok = _number(val, 0.01, 10.0)
        elif key == "laser_com":
            ok = isinstance(val, str) and bool(val.strip())
            if ok:
                val = val.strip()
        else:
            ok = type(val) is type(default)
        if ok:
            cfg[key] = val
        else:
            invalid.append(key)
    return cfg, invalid


def save(path, cfg):
    """只更新 v2 的键，保留文件里其他键（v1 的路径等字段不受影响）"""
    path = os.path.abspath(path or config_path())
    data = {}
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
        except (OSError, ValueError) as exc:
            raise ValueError(f"现有配置无法读取，未覆盖原文件: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("现有配置不是 JSON 对象，未覆盖原文件")
    normalized, invalid = _normalize(cfg)
    if invalid:
        raise ValueError("配置无效: " + ", ".join(invalid))
    for key in V2_KEYS:
        if key in cfg:
            data[key] = normalized[key]
    # 同目录临时文件 + 原子替换，写入失败时保留原配置（含旧版未知字段）。
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=os.path.dirname(path),
                                         prefix=".config-", suffix=".tmp", delete=False) as f:
            temporary = f.name
            json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and os.path.exists(temporary):
            os.unlink(temporary)
