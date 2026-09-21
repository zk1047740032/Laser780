"""配置回归测试：验证损坏配置回退、通道字段校验、旧版字段保留和原子保存失败保护。"""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "config.json"

    def write(self, value):
        self.path.write_text(json.dumps(value), encoding="utf-8-sig")

    def test_non_object_and_corrupt_json_fall_back(self):
        for value in [None, [], "runtime_hours", 17]:
            with self.subTest(value=value):
                self.write(value)
                cfg, note = config.load(self.path)
                self.assertEqual(cfg, config.default_config())
                self.assertIn("失败", note)
        self.path.write_text("{", encoding="utf-8")
        self.assertEqual(config.load(self.path)[0], config.default_config())

    def test_nested_fields_and_channel_ids_are_validated(self):
        self.write({"masters": [{"com": 3, "enabled": "false"}, {}, {}, {}],
                    "channels": [{"ch": 0}, {"ch": 33}, {"ch": True},
                                 {"ch": 2, "enabled": False, "sn": "REAL", "threshold_mw": 0.2},
                                 {"ch": 2, "sn": "REPLACED"},
                                 {"ch": 3, "sn": 15, "enabled": "false", "threshold_mw": float("nan")} ]})
        cfg, note = config.load(self.path)
        self.assertEqual(cfg["masters"][0], config.default_config()["masters"][0])
        self.assertEqual(cfg["channels"][1], {"ch": 2, "enabled": False, "sn": "REAL", "threshold_mw": 0.2})
        self.assertEqual(cfg["channels"][2], config.default_config()["channels"][2])
        self.assertIn("无效", note)

    def test_numeric_types_limits_and_integer_alarm_threshold(self):
        self.write({"runtime_hours": True, "interval_seconds": -1,
                    "warning_delay_minutes": 10 ** 1000, "alarm_threshold": float("inf")})
        cfg, note = config.load(self.path)
        self.assertEqual(cfg, config.default_config())
        self.assertIn("无效", note)
        self.write({"runtime_hours": 2.0, "alarm_threshold": 1})
        cfg, _ = config.load(self.path)
        self.assertEqual(cfg["runtime_hours"], 2)
        self.assertIs(type(cfg["runtime_hours"]), int)
        self.assertEqual(cfg["alarm_threshold"], 1)

    def test_save_preserves_legacy_fields(self):
        self.write({"laser_path": "existing.exe", "extra": {"a": 1}})
        config.save(self.path, config.default_config())
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["laser_path"], "existing.exe")
        self.assertEqual(saved["extra"], {"a": 1})
        self.assertEqual(config.load(self.path)[0], config.default_config())

    def test_replace_failure_preserves_file_and_cleans_temporary(self):
        self.write({"extra": "original"})
        original = self.path.read_bytes()
        with patch.object(config.os, "replace", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                config.save(self.path, config.default_config())
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_invalid_save_does_not_overwrite_existing_file(self):
        for existing in [None, []]:
            self.write(existing)
            original = self.path.read_bytes()
            with self.assertRaises(ValueError):
                config.save(self.path, config.default_config())
            self.assertEqual(self.path.read_bytes(), original)
        self.write({"extra": "original"})
        original = self.path.read_bytes()
        with self.assertRaises(ValueError):
            config.save(self.path, {"alarm_threshold": float("nan")})
        self.assertEqual(self.path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main(verbosity=2)
