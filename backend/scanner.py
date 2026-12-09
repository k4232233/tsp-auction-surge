"""9:25 竞价扫描: 预热代码表 → 等终态就绪 → 并发拉取边取边筛 → 先出票 → 后落盘快照。"""
from __future__ import annotations

import copy
import logging
import threading
import time
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

from app.market_time import CN_TZ, cn_now

from .enrich import LocalEnricher
from .fields import normalize_row, to_float
from .fuyao_auction import (
    BATCH_SIZE,
    AuctionFetcher,
    AuctionSourceError,
    fuyao_available,
    select_probe_codes,
)
from .store import AuctionSurgeStore
from .strategy import compile_strategy

logger = logging.getLogger(__name__)

PROBE_INTERVAL_S = 1.0
READY_STATUSES = frozenset({"ready", "final"})


class ScanBusyError(RuntimeError):
    pass


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


def ts_to_cn_date(ts_ms: int) -> date | None:
    if not ts_ms or ts_ms <= 0:
        return None
    sec = ts_ms / 1000.0 if ts_ms >= 1e11 else float(ts_ms)
    try:
        return datetime.fromtimestamp(sec, tz=CN_TZ).date()
    except (OSError, OverflowError, ValueError):
        return None


class AuctionScanner:
    def __init__(
        self,
        store: AuctionSurgeStore,
        fetcher: AuctionFetcher | None = None,
        *,
        enricher: LocalEnricher | None = None,
        clock: Callable[[], datetime] = cn_now,
        sleep: Callable[[float], None] = time.sleep,
        available: Callable[[], tuple[bool, str]] = fuyao_available,
    ) -> None:
        self.store = store
        self.fetcher = fetcher or AuctionFetcher()
        self.enricher = enricher or LocalEnricher(store.data_dir)
        self._clock = clock
        self._sleep = sleep
        self._available = available
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._universe: tuple[date, list[str]] | None = None
        self._baseline_920: tuple[date, dict[str, tuple[float | None, float | None]]] | None = None
        self._state: dict[str, Any] = {"state": "idle"}

    # ------------------------------------------------------------ state
    def status(self) -> dict[str, Any]:
        with self._state_lock:
            return copy.deepcopy(self._state)

    def _set(self, **kw: Any) -> None:
        with self._state_lock:
            self._state.update(kw)

    @property
    def busy(self) -> bool:
        return self._run_lock.locked()

    # ------------------------------------------------------------ universe
    def preload_universe(self) -> list[str]:
        today = self._clock().date()
        if self._universe and self._universe[0] == today and self._universe[1]:
            return self._universe[1]
        codes: list[str] = []
        try:
            codes = self.fetcher.load_universe()
        except Exception as exc:  # noqa: BLE001 — 退回上一份快照的代码表
            logger.warning("auction_surge: 代码表预热失败, 使用上一份快照: %s", exc)
        if not codes:
            codes = self.store.latest_universe()
        if not codes:
            raise AuctionSourceError("无法获取全市场代码表 (fuyao 行情快照不可用且无历史快照)")
        self._universe = (today, codes)
        try:
            self.enricher.preload(today)
        except Exception as exc:  # noqa: BLE001 — 本地增强预热失败不影响扫描
            logger.warning("auction_surge: 预热本地历史/行业特征失败: %s", exc)
        return codes

    def capture_baseline_920(self) -> int:
        """09:20:10 采集不可撤单阶段初始快照 (stage=live), 仅用于计算 9:20→9:25 竞价演变。"""
        today = self._clock().date()
        if self._baseline_920 is not None and self._baseline_920[0] == today:
            return len(self._baseline_920[1])
        ok, _ = self._available()
        if not ok:
            return 0
        codes = self.preload_universe()
        base_map: dict[str, tuple[float | None, float | None]] = {}

        def on_batch(items: list[dict[str, Any]]) -> None:
            for item in items:
                row = normalize_row(item)
                if row is not None:
                    base_map[row["thscode"]] = (row.get("auction_pct"), row.get("auction_amount"))

        self.fetcher.fetch_all(codes, stage="live", on_batch=on_batch)
        if base_map:
            self._baseline_920 = (today, base_map)
            logger.info("auction_surge: %s 已采集 9:20 竞价基线 %d 条", today, len(base_map))
        return len(base_map)

    # ------------------------------------------------------------ run
    def run(self, *, trigger: str = "manual", force: bool = False,
            wait_until: datetime | None = None) -> dict[str, Any]:
        if not self._run_lock.acquire(blocking=False):
            raise ScanBusyError("扫描进行中")
        try:
            return self._run(trigger=trigger, force=force, wait_until=wait_until)
        except Exception as exc:  # 记录状态后再抛
            self._set(state="error", message=str(exc),
                      finished_at=self._clock().replace(microsecond=0).isoformat())
            raise
        finally:
            self._run_lock.release()

    def _wait_ready(
        self,
        probe_codes: list[str],
        wait_until: datetime | None,
        *,
        expect_date: date | None = None,
    ) -> dict[str, Any]:
        last = ""
        while True:
            try:
                data = self.fetcher.probe(probe_codes, "final")
                phase = str(data.get("auction_phase") or "")
                status = str(data.get("data_status") or "")
                # 文档示例为 phase=final/status=ready; 实测 (2026-12-03 盘中)
                # 开盘后为 phase=closed/status=final。以 data_status 判终态。
                if status in READY_STATUSES:
                    if expect_date is not None:
                        got_date = ts_to_cn_date(int(to_float(data.get("timestamp")) or 0))
                        if got_date is not None and got_date != expect_date:
                            if wait_until is None or self._clock() >= wait_until:
                                return data
                            last = f"日期={got_date} 非今日"
                            self._set(state="waiting", message=f"等待今日竞价终态就绪 ({last})")
                            self._sleep(PROBE_INTERVAL_S)
                            continue
                    return data
                last = f"阶段={phase or '-'} 状态={status or '-'}"
            except Exception as exc:  # noqa: BLE001 — 就绪前的错误按未就绪重试
                last = str(exc)
            if wait_until is None or self._clock() >= wait_until:
                raise AuctionSourceError(f"竞价终态数据未就绪: {last}")
            self._set(state="waiting", message=f"等待竞价终态就绪 ({last})")
            self._sleep(PROBE_INTERVAL_S)

    def _run(self, *, trigger: str, force: bool, wait_until: datetime | None) -> dict[str, Any]:
        t0 = time.perf_counter()
        now = self._clock()
        with self._state_lock:
            self._state = {
                "state": "running", "trigger": trigger, "date": None,
                "started_at": now.replace(microsecond=0).isoformat(), "finished_at": None,
                "message": "准备代码表", "timings": {}, "counts": {}, "errors": [],
            }
        ok, msg = self._available()
        if not ok:
            raise AuctionSourceError(msg or "fuyao 数据源不可用")

        codes = self.preload_universe()
        probe_list = select_probe_codes(codes, BATCH_SIZE)
        self._set(message="等待竞价终态就绪")
        probe = self._wait_ready(
            probe_list,
            wait_until,
            expect_date=now.date() if trigger == "auto" else None,
        )
        wait_ms = _ms(t0)
        t_ready = time.perf_counter()

        ts_ms = int(to_float(probe.get("timestamp")) or 0)
        trade_date = ts_to_cn_date(ts_ms) or now.date()
        if trigger == "auto" and trade_date != now.date():
            self._set(state="skipped", date=trade_date.isoformat(),
                      message=f"接口数据日期 {trade_date} 非今日, 跳过 (可能为非交易日)",
                      finished_at=self._clock().replace(microsecond=0).isoformat())
            return self.status()
        self._set(date=trade_date.isoformat())

        existing = self.store.read_picks(trade_date)
        if existing is not None and not force:
            self._set(state="done", message=f"{trade_date} 已出票, 如需重扫请强制执行",
                      finished_at=self._clock().replace(microsecond=0).isoformat())
            return self.status()

        strategy = self.store.current_strategy()
        compiled = compile_strategy(strategy)
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()

        def on_batch(items: list[dict[str, Any]]) -> None:
            for item in items:
                row = normalize_row(item)
                if row is None or row["thscode"] in seen:
                    continue
                seen.add(row["thscode"])
                rows.append(row)

        self._set(state="running", message="拉取全市场竞价快照")
        t_fetch = time.perf_counter()
        probe_items = probe.get("item") if isinstance(probe.get("item"), list) else []
        probe_codes = set(probe_list)
        on_batch(probe_items)
        result = self.fetcher.fetch_all([c for c in codes if c not in probe_codes],
                                        on_batch=on_batch)
        fetch_ms = _ms(t_fetch)
        if not rows:
            raise AuctionSourceError(
                "竞价快照为空: " + ("; ".join(result.errors[:3]) or "接口未返回数据")
            )

        baseline = (
            self._baseline_920[1]
            if self._baseline_920 is not None and self._baseline_920[0] == trade_date
            else None
        )
        enriched_rows, market_summary = self.enricher.enrich_rows(
            rows, trade_date, baseline_920=baseline,
        )
        picks = compiled.run(enriched_rows)
        picked_at = self._clock().replace(microsecond=0).isoformat()
        failed = result.failed_batches
        record = {
            "date": trade_date.isoformat(),
            "picked_at": picked_at,
            "trigger": trigger,
            "strategy": compiled.strategy,
            "items": picks,
            "universe": len(codes),
            "rows": len(enriched_rows),
            "partial": failed > 0,
        }
        self.store.write_picks(trade_date, record)
        self.store.cache_snapshot(trade_date, enriched_rows)
        pick_ms = _ms(t0)
        timings = {"wait_ms": wait_ms, "fetch_ms": fetch_ms, "pick_ms": pick_ms,
                   "ready_to_pick_ms": _ms(t_ready)}
        counts = {
            "universe": len(codes), "rows": len(enriched_rows), "hits": len(picks),
            "failed_batches": failed, "total_batches": result.total_batches + 1,
            "dropped_codes": len(result.dropped_codes),
        }
        self._set(
            state="partial" if failed else "done",
            message=f"出票 {len(picks)} 只 (快照 {len(enriched_rows)} 条)"
            + (f", {failed} 批失败" if failed else ""),
            timings=timings, counts=counts, errors=result.errors[:5], picked_at=picked_at,
        )

        # 出票后再落盘全量快照 (含 9:20 基线字段), 不占出票时间
        t_persist = time.perf_counter()
        meta = {
            "date": trade_date.isoformat(), "timestamp_ms": ts_ms,
            "auction_phase": str(probe.get("auction_phase") or ""),
            "data_status": str(probe.get("data_status") or ""),
            "collected_at": picked_at, "trigger": trigger,
            "timings": timings, "counts": counts, "errors": result.errors[:5],
            "has_920_baseline": bool(market_summary.get("has_920")),
        }
        if force or not self.store.has_snapshot(trade_date):
            try:
                self.store.write_snapshot(trade_date, enriched_rows, meta)
            except Exception as exc:  # 出票已完成, 落盘失败单独提示
                logger.exception("auction_surge: 快照落盘失败")
                self._set(state="partial", message=f"已出票, 但快照落盘失败: {exc}")
        timings = {**timings, "persist_ms": _ms(t_persist), "total_ms": _ms(t0)}
        self._set(timings=timings, finished_at=self._clock().replace(microsecond=0).isoformat())
        logger.info("auction_surge: %s 出票 %d 只, 耗时 %s", trade_date, len(picks), timings)
        return self.status()
