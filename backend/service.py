"""竞价异动扩展服务门面: 组装存储 / 增强与回测 / 扫描 / 涨跌统计 / 调度, 供路由调用。"""
from __future__ import annotations

import csv
import io
import logging
import threading
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .enrich import SIGNAL_ORDER, LocalEnricher
from .fields import ALL_FIELDS
from .performance import Performance, auction_ratio
from .scanner import AuctionScanner, ScanBusyError
from .scheduler import AuctionSurgeScheduler
from .store import AuctionSurgeStore
from .strategy import compile_strategy

logger = logging.getLogger(__name__)

MAX_EXPORT_DAYS = 365  # 最多导出近 1 年 (365 自然日, 对齐 fuyao 交易日历覆盖窗口)
_ACTIVE_SIGNALS = frozenset(SIGNAL_ORDER)


def _filter_active_signals(item: dict[str, Any]) -> dict[str, Any]:
    """无快照兜底时过滤已下线的历史信号标签, 避免前端展示废弃徽章。"""
    out = dict(item)
    raw_sigs = out.get("signals")
    if isinstance(raw_sigs, list):
        kept = [
            s for s in raw_sigs
            if isinstance(s, dict) and s.get("label") in _ACTIVE_SIGNALS
        ]
        out["signals"] = kept
        out["signal_tags"] = ",".join(str(s["label"]) for s in kept)
    elif isinstance(out.get("signal_tags"), str) and out["signal_tags"]:
        kept_tags = [t for t in out["signal_tags"].split(",") if t in _ACTIVE_SIGNALS]
        out["signal_tags"] = ",".join(kept_tags)
    return out


def _stats(items: list[dict[str, Any]], key: str) -> dict[str, Any]:
    vals = [i[key] for i in items if i.get(key) is not None]
    if not vals:
        return {"n": 0, "win_rate": None, "avg": None}
    return {
        "n": len(vals),
        "win_rate": sum(1 for v in vals if v > 0) / len(vals),
        "avg": sum(vals) / len(vals),
    }


class AuctionSurgeService:
    def __init__(self, data_dir: Path, market_factory: Callable[[], Any]) -> None:
        self.store = AuctionSurgeStore(data_dir)
        self.enricher = LocalEnricher(data_dir)
        self.scanner = AuctionScanner(self.store, enricher=self.enricher)
        self.performance = Performance(self.store, market_factory)
        self.scheduler = AuctionSurgeScheduler(self.store, self.scanner, self.performance)
        self._enriched_cache: dict[str, tuple[list[dict[str, Any]], dict[str, Any]]] = {}
        self._enriched_lock = threading.Lock()

    def _enriched_snapshot(
        self, day: date,
    ) -> tuple[list[dict[str, Any]] | None, dict[str, Any] | None]:
        rows = self.store.read_snapshot(day)
        if rows is None:
            return None, None
        key = f"{day.isoformat()}:{len(rows)}:{id(rows)}"
        with self._enriched_lock:
            cached = self._enriched_cache.get(key)
            if cached is not None:
                return cached
        enriched, summary = self.enricher.enrich_rows(rows, day)
        with self._enriched_lock:
            if len(self._enriched_cache) >= 6:
                oldest = next(iter(self._enriched_cache))
                del self._enriched_cache[oldest]
            self._enriched_cache[key] = (enriched, summary)
        return enriched, summary

    # ------------------------------------------------------------ scan
    def start_manual_scan(self, *, force: bool) -> dict[str, Any]:
        """后台线程执行手动扫描, 立即返回; 前端轮询 /scan/status。"""
        if self.scanner.busy:
            raise ScanBusyError("扫描进行中")

        def run() -> None:
            try:
                self.scanner.run(trigger="manual", force=force)
            except ScanBusyError:
                pass
            except Exception as exc:  # noqa: BLE001 — 状态已记录
                logger.warning("auction_surge: 手动扫描失败: %s", exc)

        threading.Thread(target=run, name="auction-surge-manual", daemon=True).start()
        return {"accepted": True}

    # ------------------------------------------------------------ dates
    def dates(self) -> list[dict[str, Any]]:
        snaps = set(self.store.snapshot_dates())
        picks = set(self.store.picks_dates())
        return [
            {"date": d, "has_snapshot": d in snaps, "has_picks": d in picks}
            for d in sorted(snaps | picks, reverse=True)
        ]

    # ------------------------------------------------------------ picks
    def picks(self, day: date | None, strategy_id: str | None = None,
              *, recompute: bool = False) -> dict[str, Any]:
        all_dates = self.dates()
        if day is None:
            if not all_dates:
                return {"date": None, "dates": all_dates, "items": [], "official": False,
                        "partial": False, "market_summary": None,
                        "strategy": None, "stats": {}, "perf": {}, "source": "none"}
            day = date.fromisoformat(all_dates[0]["date"])

        # 确保 v1 → v2 策略迁移先执行再读 settings
        self.store.list_strategies()
        sid = strategy_id or self.store.load_settings()["strategy_id"]
        record = self.store.read_picks(day)
        record_sid = (record or {}).get("strategy", {}).get("id")
        enriched_rows, market_summary = self._enriched_snapshot(day)

        items: list[dict[str, Any]]
        if record is not None and record_sid == sid and not recompute:
            raw_items = [dict(i) for i in record.get("items") or []]
            # 若历史正式出票记录缺少新版增强字段, 用当天增强快照补齐展示;
            # 信号标签始终以当前规则重算结果为准, 避免旧版已下线标签残留并与情绪条保持一致
            if enriched_rows is not None and raw_items:
                by_code = {r["thscode"]: r for r in enriched_rows}
                items = []
                for it in raw_items:
                    enr = by_code.get(it.get("thscode"))
                    if enr is not None:
                        merged = {**enr, **it}
                        merged["signals"] = list(enr.get("signals") or [])
                        merged["signal_tags"] = str(enr.get("signal_tags") or "")
                        if merged.get("alpha_score") is None:
                            merged["alpha_score"] = enr.get("alpha_score")
                        items.append(merged)
                    else:
                        items.append(_filter_active_signals(it))
            else:
                items = [_filter_active_signals(it) for it in raw_items]
            strategy = record.get("strategy")
            source = "official"
        else:
            strategy = self.store.get_strategy(sid)
            if strategy is None:
                raise KeyError(sid)
            if enriched_rows is None:
                items, source = [], "no_snapshot"
            else:
                items, source = compile_strategy(strategy).run(enriched_rows), "recomputed"

        perf = self.performance.evaluate(
            day, [i["thscode"] for i in items],
            {i["thscode"]: auction_ratio(i) for i in items},
        )
        for i in items:
            i.update(perf["values"].get(i["thscode"], {"t0": None, "t1": None, "total": None}))
        return {
            "date": day.isoformat(),
            "dates": all_dates,
            "official": source == "official",
            "source": source,
            "record_strategy": (
                {"id": record_sid, "name": record["strategy"].get("name")} if record else None
            ),
            "picked_at": record.get("picked_at") if record else None,
            # 有批次失败时名单可能不全, 前端必须提示, 不能当作完整结果
            "partial": bool(record.get("partial")) if record else False,
            "strategy": {"id": strategy["id"], "name": strategy["name"]} if strategy else None,
            "items": items,
            "perf": {k: perf[k] for k in ("t0_status", "t1_status", "t1_date")},
            "stats": {k: _stats(items, k) for k in ("t0", "t1", "total")},
            "market_summary": market_summary,
            "snapshot_meta": self.store.read_snapshot_meta(day),
        }

    def preview(self, strategy: dict[str, Any], day: date | None) -> dict[str, Any]:
        compiled = compile_strategy(strategy)
        if day is None:
            snaps = self.store.snapshot_dates()
            if not snaps:
                return {"date": None, "count": 0, "items": []}
            day = date.fromisoformat(snaps[-1])
        enriched_rows, _ = self._enriched_snapshot(day)
        if enriched_rows is None:
            return {"date": day.isoformat(), "count": 0, "items": []}
        items = compiled.run(enriched_rows)
        return {"date": day.isoformat(), "count": len(items), "items": items[:50]}

    def backtest(self, strategy: dict[str, Any], *, max_days: int = 232) -> dict[str, Any]:
        return self.enricher.backtest_strategy(strategy, max_days=max_days)

    # ------------------------------------------------------------ export
    def export_csv(self, start: date | None, end: date | None,
                   strategy_id: str | None, *, recompute: bool = False) -> str:
        earliest = self.performance.today() - timedelta(days=MAX_EXPORT_DAYS)
        eff_start = max(start, earliest) if start is not None else earliest
        keys = [d["date"] for d in self.dates()]
        keys = sorted(
            k for k in keys
            if k >= eff_start.isoformat() and (end is None or k <= end.isoformat())
        )[-MAX_EXPORT_DAYS:]
        cols = [(n, label + (f"({u})" if u else "")) for n, _, label, u in ALL_FIELDS]
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            ["日期", "策略", "来源", "名次"]
            + [label for _, label in cols]
            + ["T+0(%)", "T+1(%)", "总盈亏(%)"]
        )

        def pct(v: Any) -> str:
            return "-" if v is None else f"{v * 100:.2f}"

        for k in keys:
            res = self.picks(date.fromisoformat(k), strategy_id, recompute=recompute)
            sname = (res.get("strategy") or {}).get("name", "")
            src = {"official": "正式出票", "recomputed": "按策略重算"}.get(res["source"], "")
            for i in res["items"]:
                writer.writerow(
                    [k, sname, src, i.get("rank")]
                    + ["" if i.get(n) is None else i.get(n) for n, _ in cols]
                    + [pct(i.get("t0")), pct(i.get("t1")), pct(i.get("total"))]
                )
        return "\ufeff" + buf.getvalue()
