"""通信回归测试：无硬件验证分段收包、脏数据恢复、地址/CRC/长度/回显校验、
激光关断确认、设备关闭并发、SN 补齐处理和模拟协议字段；不打开真实串口。

用法：.venv/Scripts/python.exe 测试脚本/通信回归测试.py
"""

import os
import struct
import sys
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from devices.laser780 import Laser780
from devices.mock_serial import MockLaserSerial, MockOpmSerial, MockSerial
from devices.opm import OpmBus, crc16


def modbus_frame(data):
    return data + crc16(data)


def laser_frame(cmd, payload, master=0, slave=0x64):
    data = bytes([0x50, master, slave, cmd, len(payload)]) + payload
    return data + Laser780._crc(data[1:]) + b"\r\n"


def quiet(*args):
    pass


class ScriptedSerial(MockSerial):
    """按每次请求提供预设回复，单字节短读且间歇无数据。"""

    def __init__(self, replies, gaps=False):
        super().__init__()
        self.replies = list(replies)
        self.requests = []
        self.gaps = gaps
        self.read_count = 0
        self.request_seen = threading.Event()

    def _handle(self, req):
        self.requests.append(req)
        self.request_seen.set()
        if not self.replies:
            return None
        reply = self.replies.pop(0)
        return reply(req) if callable(reply) else reply

    def read(self, n=1):
        self.read_count += 1
        if self.gaps and self.read_count % 3 == 0:
            return b""
        return super().read(min(n, 1))


class CommunicationTests(unittest.TestCase):
    def opm(self, serial, retries=0, timeout=0.05):
        bus = OpmBus(1, "MOCK", transport=serial, retries=retries,
                     timeout=timeout, log=quiet)
        self.addCleanup(bus.close)
        return bus

    def laser(self, serial, retries=0, timeout=0.1):
        laser = Laser780("MOCK", transport=serial, retries=retries,
                         timeout=timeout, log=quiet)
        self.addCleanup(laser.close)
        return laser

    def test_crc_matches_documented_wire_examples(self):
        for data, expected in (("0A0300000002", "C570"),
                               ("0A0400290002", "A178"),
                               ("0A060028030C", "084C")):
            with self.subTest(data=data):
                self.assertEqual(crc16(bytes.fromhex(data)), bytes.fromhex(expected))

    def test_opm_accepts_fragmented_signed_power_and_ignores_bad_frames(self):
        valid = modbus_frame(bytes.fromhex("010404") + struct.pack(">i", -1250000))
        wrong_slave = modbus_frame(bytes.fromhex("028402"))
        wrong_function = modbus_frame(bytes.fromhex("018302"))
        bad_crc = bytes.fromhex("0184020000")
        serial = ScriptedSerial([b"noise" + wrong_slave + wrong_function + bad_crc + valid], gaps=True)
        self.assertEqual(self.opm(serial, timeout=0.15).read_power(1), -1.25)
        self.assertEqual(len(serial.requests), 1)

    def test_opm_rejects_byte_count_even_with_valid_crc(self):
        # 总长、地址、功能码、CRC 均合法，但字节计数为 2，数据实际为 4 字节。
        malformed = modbus_frame(bytes.fromhex("010402000F4240"))
        self.assertIsNone(self.opm(ScriptedSerial([malformed])).read_power(1))

    def test_opm_retries_bad_crc_and_reports_only_verified_exception(self):
        good = modbus_frame(bytes.fromhex("010404000F4240"))
        serial = ScriptedSerial([good[:-1] + bytes([good[-1] ^ 1]), good])
        self.assertEqual(self.opm(serial, retries=1).read_power(1), 1.0)
        self.assertEqual(len(serial.requests), 2)
        serial = ScriptedSerial([modbus_frame(bytes.fromhex("018402")), good])
        self.assertIsNone(self.opm(serial, retries=2).read_power(1))
        self.assertEqual(len(serial.requests), 1)
        # 异常帧一旦完整到达，即可返回，无需等待读寄存器的较长正常帧。
        self.assertEqual(serial.read_count, 5)

    def test_wavelength_write_requires_exact_echo(self):
        wrong_reg = modbus_frame(bytes.fromhex("01060027030C"))
        wrong_value = modbus_frame(bytes.fromhex("01060028030D"))
        for reply in (wrong_reg, wrong_value):
            with self.subTest(reply=reply.hex()):
                self.assertFalse(self.opm(ScriptedSerial([reply])).set_wavelength(1, 780))
        serial = ScriptedSerial([lambda req: wrong_value + req])
        self.assertTrue(self.opm(serial).set_wavelength(1, 780))

    def test_laser_filters_noise_addresses_commands_and_lengths(self):
        payload = MockLaserSerial()._build_params()
        reply = (b"noise" + laser_frame(0xB7, payload, slave=0x65)
                 + laser_frame(0xB7, payload, master=1)
                 + laser_frame(0xB8, b"\0")
                 + laser_frame(0xB7, b"\0")
                 + laser_frame(0xB7, payload))
        serial = ScriptedSerial([reply], gaps=True)
        params = self.laser(serial, timeout=0.5).query()
        self.assertIsNotNone(params)
        self.assertEqual(params["current_backup_act"], 401)
        self.assertEqual(params["temp_diode_act"], 25.12)
        self.assertEqual(params["pd1"], 0x0138E8)
        self.assertEqual(len(serial.requests), 1)

    def test_laser_temperature_uses_millidegree_scale_from_real_capture(self):
        """复现实测 CSV 对应原始值，避免把 41.013 ℃再次解析成 410.13 ℃。"""
        payload = bytearray(MockLaserSerial()._build_params())
        struct.pack_into(">H", payload, 15, 22810)  # 22.810 ℃
        struct.pack_into(">H", payload, 18, 41013)  # 41.013 ℃
        struct.pack_into(">H", payload, 21, 30433)  # 30.433 ℃
        params = self.laser(ScriptedSerial([laser_frame(0xB7, payload)])).query()
        self.assertEqual(params["temp_diode_act"], 22.81)
        self.assertEqual(params["temp_grating_act"], 41.013)
        self.assertEqual(params["temp_case"], 30.433)

    def test_laser_rejects_bad_address_or_crc(self):
        payload = MockLaserSerial()._build_params()
        good = laser_frame(0xB7, payload)
        for reply in (laser_frame(0xB7, payload, slave=0x65),
                      good[:-3] + bytes([good[-3] ^ 1]) + good[-2:]):
            with self.subTest(reply=reply.hex()):
                self.assertIsNone(self.laser(ScriptedSerial([reply]), timeout=0.02).query())

    def test_laser_off_requires_disabled_state_and_exact_length(self):
        for payload in (b"", b"\1", b"\0\0"):
            with self.subTest(payload=payload):
                serial = ScriptedSerial([laser_frame(0xB8, payload)])
                self.assertFalse(self.laser(serial, timeout=0.02).laser_off())
        serial = ScriptedSerial([laser_frame(0xB8, b"\1"), laser_frame(0xB8, b"\0")])
        self.assertTrue(self.laser(serial, retries=1).laser_off())
        self.assertEqual(len(serial.requests), 2)
        self.assertEqual(serial.requests[0][5:7], b"\0\0")

    def test_sn_trims_nul_padding_and_rejects_empty_or_non_ascii(self):
        def response(sn):
            regs = bytearray(60)
            regs[1] = 1
            regs[44:60] = sn.ljust(16, b"\0")
            return modbus_frame(b"\1\3\x3c" + regs)
        for raw, expected in ((b"ABC123", "ABC123"), (b"  ABC  ", "ABC"),
                              (b"", None), (b"\xffABC", None)):
            with self.subTest(raw=raw):
                self.assertEqual(self.opm(ScriptedSerial([response(raw)])).probe(1), expected)

    def test_short_write_is_not_reported_as_success(self):
        class ShortWriter(MockOpmSerial):
            def write(self, req):
                super().write(req)
                return len(req) - 1
        self.assertIsNone(self.opm(ShortWriter()).read_power(1))

    def test_close_cancels_retry_loop_and_prevents_future_io(self):
        for kind in ("laser", "opm"):
            with self.subTest(kind=kind):
                serial = ScriptedSerial([])
                device = (self.laser(serial, timeout=3, retries=10) if kind == "laser"
                          else self.opm(serial, timeout=3, retries=10))
                results = []
                operation = device.query if kind == "laser" else lambda: device.read_power(1)
                worker = threading.Thread(target=lambda: results.append(operation()), daemon=True)
                worker.start()
                self.assertTrue(serial.request_seen.wait(1))
                started = time.monotonic()
                device.close()
                worker.join(1)
                self.assertFalse(worker.is_alive())
                self.assertLess(time.monotonic() - started, 1)
                self.assertEqual(results, [None])
                self.assertIsNone(operation())
                self.assertEqual(len(serial.requests), 1)
                self.assertFalse(serial.is_open)

    def test_concurrent_transactions_do_not_interleave(self):
        for kind in ("laser", "opm"):
            with self.subTest(kind=kind):
                release_first = threading.Event()
                second_write = threading.Event()

                def reply(req):
                    if not serial.request_seen.is_set():
                        raise AssertionError("请求事件应已由模拟串口设置")
                    if len(serial.requests) == 1:
                        release_first.wait(1)
                    else:
                        second_write.set()
                    if kind == "laser":
                        return laser_frame(0xB7, MockLaserSerial()._build_params())
                    return modbus_frame(bytes.fromhex("010404000F4240"))

                serial = ScriptedSerial([reply, reply])
                device = self.laser(serial) if kind == "laser" else self.opm(serial)
                operation = device.query if kind == "laser" else lambda: device.read_power(1)
                results = []
                worker1 = threading.Thread(target=lambda: results.append(operation()), daemon=True)
                worker2 = threading.Thread(target=lambda: results.append(operation()), daemon=True)
                worker1.start()
                self.assertTrue(serial.request_seen.wait(1))
                worker2.start()
                try:
                    self.assertFalse(second_write.wait(0.05))
                finally:
                    release_first.set()
                    worker1.join(1)
                    worker2.join(1)
                self.assertFalse(worker1.is_alive() or worker2.is_alive())
                self.assertEqual(len(results), 2)
                self.assertTrue(all(result is not None for result in results))

    def test_real_serial_construction_uses_bounded_read_and_write_timeouts(self):
        # 替换 serial.Serial 构造器，确保测试绝不接触实际设备。
        with patch("serial.Serial", return_value=MockLaserSerial()) as factory:
            device = Laser780("NOT_A_REAL_PORT", timeout=0.2)
            device.close()
            self.assertEqual(factory.call_args.kwargs["write_timeout"], 0.2)
            self.assertLessEqual(factory.call_args.kwargs["timeout"], 0.05)
        with patch("serial.Serial", return_value=MockOpmSerial()) as factory:
            device = OpmBus(1, "NOT_A_REAL_PORT", timeout=0.2)
            device.close()
            self.assertEqual(factory.call_args.kwargs["write_timeout"], 0.2)
            self.assertLessEqual(factory.call_args.kwargs["timeout"], 0.05)

    def test_mock_rejects_malformed_requests_and_illegal_registers(self):
        laser = MockLaserSerial()
        for req in (b"", b"\x50", laser_frame(0xA8, b""), laser_frame(0xA8, b"\2\0")):
            self.assertIsNone(laser._handle(req))
        bus = self.opm(MockOpmSerial())
        self.assertEqual(bus.read_regs(1, 3, 0x2B, 2), [0, 0])
        self.assertIsNone(bus.read_regs(1, 3, 0x2D, 1))
        self.assertFalse(bus.set_wavelength(1, 1111))
        self.assertTrue(bus.set_wavelength(1, 780))
        self.assertEqual(bus.ser.wavelengths[1], 780)

    def test_invalid_parameters_never_write_and_disable_resets_backoff(self):
        serial = ScriptedSerial([])
        bus = self.opm(serial)
        for fc, start, count in ((6, 0, 1), (3, -1, 1), (3, 0, 126), (3, 65535, 2)):
            with self.subTest(fc=fc, start=start, count=count):
                with self.assertRaises(ValueError):
                    bus.read_regs(1, fc, start, count)
        for nm in (780.5, float("nan"), float("inf"), 0, -1, 65536):
            with self.assertRaises(ValueError):
                bus.set_wavelength(1, nm)
        self.assertEqual(serial.requests, [])
        for channel in bus.channels:
            channel.enabled = False
            channel.fail_streak = 3
        bus.poll_once()
        self.assertTrue(all(ch.fail_streak == 0 for ch in bus.channels))


if __name__ == "__main__":
    unittest.main(verbosity=2)
