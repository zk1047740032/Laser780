"""监控业务引擎（与 UI 解耦，可无 GUI 独立运行/测试）

职责：采集循环（激光器 0xA9 + 各主站并行轮询）、Excel 分表记录、
低功率报警状态机（暂停计时/蜂鸣/倒计时/延时关停/继续）。
线程模型：start() 后主循环一个线程 + 蜂鸣一个线程；
每轮采集用线程池并行轮询各主站（4 个 COM 口互不阻塞）。
"""

import glob
import json
import math
import os
import sqlite3
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

try:
    import winsound
except ImportError:
    winsound = None

BEEP_FREQ_HZ = 2600
BEEP_MS = 2000

STATE_IDLE = "idle"
STATE_RUNNING = "running"
STATE_WARNING = "warning"
STATE_STOPPED = "stopped"
STATE_FINISHED = "finished"

LASER_DATA_FIELDS = [
    ("current_act", "电流1"),
    ("current_backup_act", "电流2"),
    ("temp_grating_act", "温度"),
    ("temp_diode_act", "二极管1温度"),
    ("pd1", "Power1"),
    ("pd2", "Power2"),
    ("power_pd", "Power"),
    ("temp_case", "箱温度"),
]


class XlsxRecorder:
    """逐轮持久化到 SQLite 日志，结束时原子导出多工作表 Excel。"""

    MAX_ROWS = 1_048_576
    JOURNAL_SUFFIX = ".recording.sqlite3"

    def __init__(self, path, buses):
        self.path = os.fspath(path)
        buses_by_master = {bus.master: bus for bus in buses}
        self.masters = sorted(buses_by_master)
        self.channels = {
            master: sorted(buses_by_master[master].channels,
                           key=lambda c: getattr(c, "addr", c.ch))
            for master in self.masters
        }
        self.journal_path = self.path + self.JOURNAL_SUFFIX
        self.connection = None
        self.sample_no = 0

    def __enter__(self):
        if os.path.exists(self.path) or os.path.exists(self.journal_path):
            raise FileExistsError(f"数据文件已存在，拒绝覆盖: {self.path}")
        try:
            import xlsxwriter  # noqa: F401 - 启动前确认最终导出依赖可用
        except ImportError:
            raise RuntimeError("缺少 XlsxWriter，请先执行 pip install XlsxWriter") from None
        self.connection = sqlite3.connect(self.journal_path)
        self.connection.execute("PRAGMA journal_mode=DELETE")
        self.connection.execute("PRAGMA synchronous=FULL")
        self.connection.execute(
            "CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self.connection.execute(
            "CREATE TABLE samples ("
            "sample_no INTEGER NOT NULL, master INTEGER NOT NULL, timestamp TEXT NOT NULL, "
            "laser_values TEXT NOT NULL, power_values TEXT NOT NULL, "
            "PRIMARY KEY (sample_no, master))")
        self.connection.execute(
            "CREATE INDEX samples_by_master ON samples(master, sample_no)")
        structure = {str(master): [c.ch for c in self.channels[master]]
                     for master in self.masters}
        self.connection.execute(
            "INSERT INTO metadata(key, value) VALUES (?, ?)",
            ("structure", json.dumps(structure, ensure_ascii=False)))
        self.connection.commit()
        return self

    @staticmethod
    def _number_or_blank(value):
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value if math.isfinite(value) else None
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None if value in (None, "") else str(value)
        return number if math.isfinite(number) else None

    def write_sample(self, timestamp, params, results):
        if self.sample_no + 1 >= self.MAX_ROWS:
            raise OverflowError("采集数据超过 Excel 单表行数上限")
        sample_no = self.sample_no + 1
        laser_values = [self._number_or_blank((params or {}).get(key))
                        for key, _ in LASER_DATA_FIELDS]
        timestamp_text = timestamp.isoformat(sep=" ", timespec="seconds")
        rows = []
        for master in self.masters:
            power_values = [self._number_or_blank(results.get(id(c)))
                            for c in self.channels[master]]
            rows.append((sample_no, master, timestamp_text,
                         json.dumps(laser_values, ensure_ascii=False, allow_nan=False),
                         json.dumps(power_values, ensure_ascii=False, allow_nan=False)))
        with self.connection:
            self.connection.executemany(
                "INSERT INTO samples(sample_no, master, timestamp, laser_values, power_values) "
                "VALUES (?, ?, ?, ?, ?)", rows)
        self.sample_no = sample_no

    def __exit__(self, exc_type, exc_value, traceback):
        export_error = None
        if self.connection is not None:
            try:
                _export_recording(self.connection, self.path)
            except Exception as error:
                export_error = error
            finally:
                self.connection.close()
                self.connection = None
        if export_error is None:
            os.remove(self.journal_path)
        elif exc_type is None:
            raise export_error
        return False


def _write_xlsx_value(worksheet, row, column, value, number_format):
    if value is None:
        return
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        result = worksheet.write_number(row, column, value, number_format)
    else:
        result = worksheet.write(row, column, value)
    if result:
        raise OSError(f"Excel 单元格写入失败，错误码 {result}")


def _export_recording(connection, target_path):
    """从已提交的持久化日志生成 Excel，并在同目录原子替换目标文件。"""
    if os.path.exists(target_path):
        raise FileExistsError(f"数据文件已存在，拒绝覆盖: {target_path}")
    import xlsxwriter

    structure_row = connection.execute(
        "SELECT value FROM metadata WHERE key = 'structure'").fetchone()
    if structure_row is None:
        raise ValueError("恢复日志缺少主站结构信息")
    structure = {int(master): channels
                 for master, channels in json.loads(structure_row[0]).items()}
    output_dir = os.path.dirname(os.path.abspath(target_path))
    descriptor, temporary_path = tempfile.mkstemp(
        prefix=".laser780-export-", suffix=".xlsx", dir=output_dir)
    os.close(descriptor)
    workbook = None
    try:
        workbook = xlsxwriter.Workbook(temporary_path, {"constant_memory": True})
        header_format = workbook.add_format({
            "bold": True, "font_color": "#FFFFFF", "bg_color": "#2D6CDF",
            "align": "center", "valign": "vcenter", "border": 1,
            "border_color": "#D9E2F3",
        })
        time_format = workbook.add_format({"num_format": "yyyy-mm-dd hh:mm:ss"})
        number_format = workbook.add_format({"num_format": "0.######"})
        for master in sorted(structure):
            channel_numbers = structure[master]
            worksheet = workbook.add_worksheet(f"主站{master}")
            headers = (["时间"] + [name for _, name in LASER_DATA_FIELDS]
                       + [f"光学功率{number}" for number in channel_numbers])
            worksheet.write_row(0, 0, headers, header_format)
            worksheet.freeze_panes(1, 1)
            worksheet.autofilter(0, 0, 0, len(headers) - 1)
            worksheet.set_row(0, 22)
            worksheet.set_column(0, 0, 20, time_format)
            worksheet.set_column(1, len(headers) - 1, 14, number_format)
            cursor = connection.execute(
                "SELECT timestamp, laser_values, power_values FROM samples "
                "WHERE master = ? ORDER BY sample_no", (master,))
            for row_index, (timestamp, laser_json, power_json) in enumerate(cursor, start=1):
                if row_index >= XlsxRecorder.MAX_ROWS:
                    raise OverflowError(f"主站{master}的数据超过 Excel 单表行数上限")
                result = worksheet.write_datetime(
                    row_index, 0, datetime.fromisoformat(timestamp), time_format)
                if result:
                    raise OSError(f"Excel 时间写入失败，错误码 {result}")
                values = json.loads(laser_json) + json.loads(power_json)
                for column, value in enumerate(values, start=1):
                    _write_xlsx_value(worksheet, row_index, column, value, number_format)
        workbook.close()
        workbook = None
        os.replace(temporary_path, target_path)
    except Exception:
        if workbook is not None:
            try:
                workbook.close()
            except Exception:
                pass
        try:
            os.remove(temporary_path)
        except OSError:
            pass
        raise


def find_recording_journals(directory):
    return sorted(glob.glob(os.path.join(os.fspath(directory),
                                         f"*.xlsx{XlsxRecorder.JOURNAL_SUFFIX}")))


def recover_recordings(directory):
    """恢复异常退出遗留的日志；返回供 UI 展示的级别和消息。"""
    messages = []
    for journal_path in find_recording_journals(directory):
        target_path = journal_path[:-len(XlsxRecorder.JOURNAL_SUFFIX)]
        if os.path.exists(target_path):
            messages.append(("WARNING", f"恢复日志对应的工作簿已存在，已保留日志: {journal_path}"))
            continue
        try:
            connection = sqlite3.connect(journal_path)
            try:
                _export_recording(connection, target_path)
            finally:
                connection.close()
            os.remove(journal_path)
            messages.append(("SUCCESS", f"已恢复异常中断的数据: {target_path}"))
        except Exception as error:
            messages.append(("ERROR", f"恢复采集日志失败，日志已保留: {journal_path} ({error})"))
    return messages


class EngineCallbacks:
    """引擎事件回调基类。所有方法都可能在非 UI 线程被调用，UI 侧需转 Qt 信号。"""

    def log(self, level, message):
        print(f"[{level}] {message}")

    def state_changed(self, state):
        pass

    def laser_params(self, params):
        """params: 0xA9 解析 dict，读取失败为 None"""
        pass

    def channel_update(self, channel, power_mw):
        """每轮每通道一次；power_mw 读取失败/禁用为 None"""
        pass

    def sample_complete(self, timestamp, powers):
        """一轮采集完成；powers 为全局通道号到功率值的映射。"""
        pass

    def stats(self, data_count, elapsed_sec):
        pass

    def warning_enter(self, low_channels):
        """low_channels: 全局通道号列表"""
        pass

    def warning_countdown(self, remaining_sec):
        pass

    def warning_laser_off(self, ok):
        pass

    def warning_continue(self):
        pass

    def finished(self, reason):
        """reason: runtime_reached / stopped / error"""
        pass


class MonitorEngine:
    def __init__(self, laser, buses, channels, xlsx_path, *,
                 runtime_hours, interval_seconds, warning_delay_minutes,
                 alarm_threshold_mw, callbacks=None):
        """
        laser:    Laser780 实例
        buses:    启用的 OpmBus 列表（并行轮询）
        channels: 全部 32 个 OpmChannel（按 CH1..32 排序；只有被 buses
                  覆盖且 enabled 的通道参与采集与报警）
        """
        self.laser = laser
        self.buses = list(buses)
        self.channels = list(channels)
        self.xlsx_path = os.fspath(xlsx_path)
        self.runtime_seconds = self._number(runtime_hours, "运行时长", positive=True) * 3600
        self.interval = self._number(interval_seconds, "采集间隔", positive=True)
        self.warning_delay_sec = self._number(warning_delay_minutes, "预警延迟") * 60
        self.global_threshold = self._number(alarm_threshold_mw, "报警阈值")
        if not math.isfinite(self.runtime_seconds) or not math.isfinite(self.warning_delay_sec):
            raise ValueError("运行时长或预警延迟过大")
        self.cb = callbacks or EngineCallbacks()

        self._lock = threading.RLock()
        self.state = STATE_IDLE
        self.running = False
        self.data_count = 0
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._pool = None
        self._beep_on = threading.Event()
        self._beep_stop = threading.Event()
        self._beep_thread = None
        self.warning_active = False
        self.warning_time = None
        self.laser_off_sent = False
        self._t_start = None
        self._t_end = None
        self._paused_total = 0.0
        self._pause_since = None
        self._last_countdown = None
        self._last_off_attempt = None
        self._off_in_progress = False
        self._resume_requested = False

    @staticmethod
    def _number(value, name, *, positive=False):
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{name}必须是有限数值") from None
        if not math.isfinite(number) or number < 0 or (positive and number == 0):
            raise ValueError(f"{name}必须是有限{'正数' if positive else '非负数'}")
        return number

    def _notify(self, method, *args):
        """界面或日志回调失败不应终止采集或阻断自动关停。"""
        try:
            getattr(self.cb, method)(*args)
        except Exception as exc:
            if method != "log":
                try:
                    self.cb.log("ERROR", f"监控回调 {method} 异常: {exc}")
                except Exception:
                    pass

    # ---------- 对外控制 ----------
    def start(self):
        with self._lock:
            # running 在请求停止时已为 False，但串口轮询可能仍在退出中。
            if self.running or self.is_alive():
                return False
            self.running = True
            self._stop.clear()
            self._wake.clear()
            self._beep_stop.clear()
            self._beep_on.clear()
            self.data_count = 0
            self.warning_active = False
            self.warning_time = None
            self.laser_off_sent = False
            self._t_start = time.monotonic()
            self._t_end = None
            self._paused_total = 0.0
            self._pause_since = None
            self._last_countdown = None
            self._last_off_attempt = None
            self._off_in_progress = False
            self._resume_requested = False
            self._pool = None
            self._thread = threading.Thread(target=self._worker, daemon=True,
                                            name="laser-monitor")
            # 必须先通知 running，避免快速报错/报警后又收到过期的 running。
            self._set_state(STATE_RUNNING)
            try:
                self._thread.start()
            except Exception as exc:
                self.running = False
                self._t_end = time.monotonic()
                self._stop.set()
                self._notify("log", "ERROR", f"监控线程启动失败: {exc}")
                self._set_state(STATE_STOPPED)
                self._notify("finished", "error")
                return False
            return True

    def continue_monitor(self):
        """解除报警：恢复采集与计时（暂停时长不计入运行时长）"""
        with self._lock:
            if not self.running or self._stop.is_set() or not self.warning_active:
                return False
            if self._off_in_progress:
                # 串口指令无法撤回；先等在途关停结束，再正式恢复，UI 不等串口锁。
                self._resume_requested = True
                return True
            self._continue_locked()
            return True

    def _continue_locked(self):
        self._finish_pause(time.monotonic())
        self.warning_active = False
        self.warning_time = None
        self.laser_off_sent = False
        self._last_countdown = None
        self._beep_on.clear()
        self._resume_requested = False
        self._set_state(STATE_RUNNING)
        self._notify("warning_continue")
        self._wake.set()

    def _finish_pause(self, now):
        if self._pause_since is not None:
            self._paused_total += now - self._pause_since
            self._pause_since = None

    def stop_monitor(self):
        with self._lock:
            if self._t_start is not None and self._t_end is None:
                self._t_end = time.monotonic()
            self.running = False
            self._stop.set()
            self._wake.set()
            self._beep_on.clear()
            self._beep_stop.set()

    def join(self, timeout=5):
        """等待所有采集任务退出；返回是否已退出，超时不会关闭正在使用的串口。"""
        thread = self._thread
        if thread is not None and thread.ident is not None:
            if thread is threading.current_thread():
                return False
            thread.join(timeout)
        return not self.is_alive()

    def is_alive(self):
        """包含停止请求后等待串口任务完成的回收阶段。"""
        return self._thread is not None and self._thread.is_alive()

    def elapsed_effective(self):
        """已运行时长（秒，扣除报警暂停）"""
        with self._lock:
            if self._t_start is None:
                return 0.0
            now = self._t_end if self._t_end is not None else time.monotonic()
            paused = self._paused_total
            if self._pause_since is not None:
                paused += now - self._pause_since
            return max(0.0, now - self._t_start - paused)

    # ---------- 主循环 ----------
    def _worker(self):
        reason = "stopped"
        try:
            # 老化记录不可被同名文件静默覆盖。
            with XlsxRecorder(self.xlsx_path, self.buses) as recorder:
                self._pool = ThreadPoolExecutor(max_workers=max(1, len(self.buses)),
                                                thread_name_prefix="opm-poll")
                active_ids = {id(c) for bus in self.buses for c in bus.channels}
                while self.running and not self._stop.is_set():
                    if self.warning_active:
                        self._warning_step()
                        self._wake.wait(0.1)
                        self._wake.clear()
                        continue
                    # 最后一轮慢读取即使跨过运行期限，已确认的报警仍须处理。
                    if self.elapsed_effective() >= self.runtime_seconds:
                        reason = "runtime_reached"
                        break
                    next_round = time.monotonic() + self.interval
                    self._collect(recorder, active_ids)
                    self._sleep_interval(next_round)
        except Exception as e:
            self._notify("log", "ERROR", f"监控线程异常: {e}")
            reason = "error"
            # 记录失败不能吞掉同一轮已经确认的低功率报警。
            # 保留原延迟和用户停止/继续的控制权；关停完成后以 error 结束。
            if self.warning_active:
                self._notify("log", "ERROR", "采集已异常终止；本次预警延时关停继续执行")
                while (self.running and not self._stop.is_set()
                       and self.warning_active and not self.laser_off_sent):
                    self._warning_step()
                    self._wake.wait(0.1)
                    self._wake.clear()
        finally:
            with self._lock:
                if self._t_end is None:
                    self._t_end = time.monotonic()
                self._finish_pause(self._t_end)
                self.running = False
                self.warning_active = False
                self.warning_time = None
                self._resume_requested = False
                self._stop.set()
                self._beep_on.clear()
                self._beep_stop.set()
            if self._pool is not None:
                # finished 表示再无串口任务，供 UI 安全回收连接。
                self._pool.shutdown(wait=True, cancel_futures=True)
            if self._beep_thread is not None:
                self._beep_thread.join()
            with self._lock:
                self._notify("stats", self.data_count, int(self.elapsed_effective()))
                self._set_state(STATE_FINISHED if reason == "runtime_reached" else STATE_STOPPED)
                self._notify("finished", reason)

    def _sleep_interval(self, deadline):
        while self.running and not self._stop.is_set() and not self.warning_active:
            # 从本轮开始计采集间隔；运行期限短于间隔时也必须准时结束。
            remaining = min(deadline - time.monotonic(),
                            self.runtime_seconds - self.elapsed_effective())
            if remaining <= 0:
                return
            self._wake.wait(remaining)
            self._wake.clear()

    def _collect(self, recorder, active_ids):
        try:
            params = self.laser.query()
            if params is not None and not isinstance(params, dict):
                raise ValueError("激光器返回了无效参数")
        except Exception as exc:
            params = None
            self._notify("log", "WARNING", f"[激光器] 本轮读取异常: {exc}")
        if self._stop.is_set():
            return
        if params is None:
            self._notify("log", "WARNING", "[激光器] 本轮读取失败")
        self._notify("laser_params", params)
        if self._stop.is_set():
            return

        results = {}
        # 采集中刚启用但尚未轮询的通道，本轮不制造虚假的读取失败。
        enabled_ids = {id(c) for c in self.channels if c.enabled}
        if self.buses:
            futures = {self._pool.submit(bus.poll_once): bus for bus in self.buses}
            for fut in as_completed(futures):
                if self._stop.is_set():
                    return
                bus = futures[fut]
                try:
                    bus_results = dict((id(ch), power) for ch, power in fut.result())
                except Exception as exc:
                    self._notify("log", "ERROR",
                                 f"[功率计] 主站{getattr(bus, 'master', '?')}轮询异常: {exc}")
                    bus_results = {}
                results.update(bus_results)

        if self._stop.is_set():
            return

        timestamp = datetime.now()
        low = []
        for c in self.channels:
            if id(c) not in active_ids or id(c) not in enabled_ids or not c.enabled:
                results[id(c)] = None
                continue
            p = results.get(id(c))
            try:
                p = float(p) if p is not None else None
                if p is not None and not math.isfinite(p):
                    p = None
            except (TypeError, ValueError, OverflowError):
                p = None
            results[id(c)] = p
            threshold = c.threshold_mw if c.threshold_mw is not None else self.global_threshold
            try:
                threshold = self._number(threshold, f"CH{c.ch}阈值")
            except ValueError as exc:
                self._notify("log", "ERROR", str(exc))
                low.append(c.ch)
                continue
            if p is None or p < threshold:
                low.append(c.ch)
        try:
            recorder.write_sample(timestamp, params, results)
        except Exception:
            if low:
                self._enter_warning(low)
            raise
        with self._lock:
            self.data_count += 1
            self._notify("stats", self.data_count, int(self.elapsed_effective()))

        for c in self.channels:
            power = results.get(id(c))
            c.power_mw = power
            c.online = power is not None
            self._notify("channel_update", c, power)
        self._notify("sample_complete", timestamp,
                     {c.ch: results.get(id(c)) for c in self.channels})

        if low and not self.warning_active:
            self._enter_warning(low)

    # ---------- 报警状态机 ----------
    def _enter_warning(self, low):
        with self._lock:
            if not self.running or self._stop.is_set() or self.warning_active:
                return
            self.warning_active = True
            now = time.monotonic()
            self.warning_time = now
            self._pause_since = now
            self.laser_off_sent = False
            self._last_countdown = None
            self._last_off_attempt = None
            self._beep_on.set()
            if self._beep_thread is None or not self._beep_thread.is_alive():
                self._beep_thread = threading.Thread(target=self._beep_loop, daemon=True,
                                                      name="monitor-alarm")
                self._beep_thread.start()
            self._set_state(STATE_WARNING)
            self._notify("log", "ERROR", f"预警！功率低于阈值的通道: {low}，已暂停采集与计时")
            self._notify("warning_enter", low)
            self._wake.set()

    def _warning_step(self):
        with self._lock:
            if (not self.running or self._stop.is_set() or not self.warning_active
                    or self.laser_off_sent or self._off_in_progress):
                return
            now = time.monotonic()
            remaining = self.warning_delay_sec - (now - self.warning_time)
            r = max(0, math.ceil(remaining))
            if r != self._last_countdown:
                self._last_countdown = r
                self._notify("warning_countdown", r)
            if remaining > 0:
                return
            if self._last_off_attempt is not None and now - self._last_off_attempt < 1.0:
                return
            # 回调可重入并请求停止/继续，必须在真正发指令前再次核对状态。
            if not self.running or self._stop.is_set() or not self.warning_active:
                return
            self._last_off_attempt = now
            self._off_in_progress = True
        self._notify("log", "ERROR", "延迟时间已到，正在关闭激光器...")
        if self._stop.is_set():
            with self._lock:
                self._off_in_progress = False
            return
        try:
            ok = bool(self.laser.laser_off())
        except Exception as exc:
            ok = False
            self._notify("log", "ERROR", f"激光器关闭异常: {exc}")
        with self._lock:
            self._off_in_progress = False
            if not self.running or self._stop.is_set():
                return
            if ok:
                self.laser_off_sent = True
                self._beep_on.clear()
                self._notify("log", "ERROR", "激光器已关闭")
            else:
                self._notify("log", "ERROR", "激光器关闭失败，稍后重试")
            self._notify("warning_laser_off", ok)
            if self._resume_requested and self.running and not self._stop.is_set():
                self._continue_locked()

    def _beep_loop(self):
        # 报警解除后保留一个空闲线程，避免连续两次报警交界处丢失蜂鸣。
        while not self._beep_stop.is_set():
            if not self._beep_on.wait(0.05) or self._beep_stop.is_set():
                continue
            if winsound is not None:
                try:
                    # 短片段便于停止/继续及时取消声音，持续报警仍保持同一频率。
                    winsound.Beep(BEEP_FREQ_HZ, min(BEEP_MS, 100))
                    continue
                except Exception:
                    pass
            self._beep_stop.wait(0.1)

    def _set_state(self, state):
        self.state = state
        self._notify("state_changed", state)
