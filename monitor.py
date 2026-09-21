"""监控业务引擎（与 UI 解耦，可无 GUI 独立运行/测试）

职责：采集循环（激光器 0xA9 + 各主站并行轮询）、CSV 记录、
低功率报警状态机（暂停计时/蜂鸣/倒计时/延时关停/继续）。
线程模型：start() 后主循环一个线程 + 蜂鸣一个线程；
每轮采集用线程池并行轮询各主站（4 个 COM 口互不阻塞）。
"""

import csv
import math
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

LASER_CSV_FIELDS = [
    ("current_act", "电流1"),
    ("current_backup_act", "电流2"),
    ("temp_grating_act", "温度"),
    ("temp_diode_act", "二极管1温度"),
    ("pd1", "Power1"),
    ("pd2", "Power2"),
    ("power_pd", "Power"),
    ("temp_case", "箱温度"),
]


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
    def __init__(self, laser, buses, channels, csv_path, *,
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
        self.csv_path = csv_path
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
            with open(self.csv_path, "x", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["时间"] + [name for _, name in LASER_CSV_FIELDS]
                                + [f"光学功率{c.ch}" for c in self.channels])
                f.flush()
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
                    self._collect(writer, f, active_ids)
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

    def _collect(self, writer, f, active_ids):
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

        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        row = [ts] + [(params or {}).get(key, "") for key, _ in LASER_CSV_FIELDS]
        low = []
        for c in self.channels:
            if id(c) not in active_ids or id(c) not in enabled_ids or not c.enabled:
                row.append("")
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
            row.append("" if p is None else round(p, 6))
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
            writer.writerow(row)
            f.flush()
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
