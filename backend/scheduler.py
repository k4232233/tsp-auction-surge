"""页面自管的交易日调度 (单进程单实例, 后台守护线程, 1s 节拍)。

- 09:19:30 预热代码表与本地历史/行业特征 (仅开启自动扫描时, 错开 9:20 节点);
- 09:20:10 采集不可撤单阶段基线快照 (stage=live, 09:21:00 截止), 计算 9:20→9:25 演变;
- 09:25:10 自动扫描, 等终态就绪最晚到 09:30, 过窗不补扫;
- 15:05:00 冻结全市场收盘值 (T+0 / T+1 口径), 失败每分钟重试到 20:00。
"""
from __future__ import annotations

import contextlib
import logging
import sqlite3
import threading
from collections.abc import Callable
from datetime import date, datetime, timedelta
from datetime import time as dt_time

from app.market_time import cn_now

from .performance import Performance, default_is_trading_day
from .scanner import AuctionScanner, ScanBusyError
from .store import AuctionSurgeStore

logger = logging.getLogger(__name__)

PRELOAD_AT = dt_time(9, 19, 30)
BASELINE_AT = dt_time(9, 20, 10)
BASELINE_END = dt_time(9, 21)
SCAN_AT = dt_time(9, 25, 10)
SCAN_END = dt_time(9, 30)
FREEZE_AT = dt_time(15, 5)
FREEZE_END = dt_time(20, 0)
FREEZE_RETRY = timedelta(seconds=60)


class AuctionSurgeScheduler:
    def __init__(
        self,
        store: AuctionSurgeStore,
        scanner: AuctionScanner,
        performance: Performance,
        *,
        clock: Callable[[], datetime] = cn_now,
        is_trading_day: Callable[[datetime], bool] = default_is_trading_day,
    ) -> None:
        self.store = store
        self.scanner = scanner
        self.performance = performance
        self._clock = clock
        self._is_trading_day = is_trading_day
        self._trading_cache: tuple[date, bool] | None = None
        self._preload_done: date | None = None
        self._baseline_done: date | None = None
        self._scan_done: date | None = None
        self._freeze_done: date | None = None
        self._freeze_next: datetime | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lease: sqlite3.Connection | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _trading(self, now: datetime) -> bool:
        if now.isoweekday() > 5:
            return False
        if self._trading_cache and self._trading_cache[0] == now.date():
            return self._trading_cache[1]
        verdict = self._is_trading_day(now)
        self._trading_cache = (now.date(), verdict)
        return verdict

    def _scan_window(self, now: datetime) -> datetime:
        return now.replace(hour=SCAN_END.hour, minute=SCAN_END.minute, second=0, microsecond=0)

    def tick(self, now: datetime | None = None) -> None:
        now = now or self._clock()
        today, t = now.date(), now.time()
        if now.isoweekday() > 5:
            return
        auto = self.store.load_settings()["auto_enabled"]

        if auto and PRELOAD_AT <= t < SCAN_END and self._preload_done != today:
            self._preload_done = today
            if self._trading(now):
                try:
                    self.scanner.preload_universe()
                except Exception as exc:  # noqa: BLE001 — 扫描时会再试一次
                    logger.warning("auction_surge: 预热代码表失败: %s", exc)

        if auto and BASELINE_AT <= t < BASELINE_END and self._baseline_done != today:
            self._baseline_done = today
            if self._trading(now):
                try:
                    self.scanner.capture_baseline_920()
                except Exception as exc:  # noqa: BLE001 — 9:20 基线失败不阻断 9:25 出票
                    logger.warning("auction_surge: 采集 9:20 竞价基线失败: %s", exc)

        if auto and SCAN_AT <= t < SCAN_END and self._scan_done != today:
            self._scan_done = today
            if self._trading(now) and self.store.read_picks(today) is None:
                try:
                    self.scanner.run(trigger="auto", wait_until=self._scan_window(now))
                except ScanBusyError:
                    logger.info("auction_surge: 已有扫描在运行, 跳过自动扫描")
                except Exception as exc:  # noqa: BLE001 — 状态已记录在 scanner
                    logger.warning("auction_surge: 自动扫描失败: %s", exc)

        if (
            FREEZE_AT <= t < FREEZE_END
            and self._freeze_done != today
            and (self._freeze_next is None or now >= self._freeze_next)
        ):
            if self.store.has_closes(today) or not self._trading(now):
                self._freeze_done = today
            elif auto or self.store.snapshot_dates():
                try:
                    count = self.performance.freeze(today)
                    self._freeze_done = today
                    logger.info("auction_surge: %s 收盘冻结 %d 条", today, count)
                except Exception as exc:  # noqa: BLE001
                    self._freeze_next = now + FREEZE_RETRY
                    logger.warning("auction_surge: 收盘冻结失败, 1 分钟后重试: %s", exc)
            else:
                self._freeze_done = today

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # 调度线程不能退出
                logger.exception("auction_surge: 调度节拍异常")
            self._stop.wait(1.0)

    def start(self) -> bool:
        """抢单实例租约后启动线程; 已有其他 worker 持有租约时返回 False。"""
        if self.running:
            return True
        root = self.store.root
        root.mkdir(parents=True, exist_ok=True)
        try:
            lease = sqlite3.connect(root / "scheduler.lock", timeout=0, check_same_thread=False)
            lease.execute("BEGIN EXCLUSIVE")
        except sqlite3.Error:
            logger.info("auction_surge: 调度租约被其他进程持有, 本进程不运行调度")
            return False
        self._lease = lease
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="auction-surge-scheduler",
                                        daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
        self._thread = None
        if self._lease is not None:
            with contextlib.suppress(sqlite3.Error):
                self._lease.close()
            self._lease = None
