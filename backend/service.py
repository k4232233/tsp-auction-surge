"""竞价异动扩展服务门面: 组装存储 / 扫描 / 涨跌统计 / 调度, 供路由调用。"""
from __future__ import annotations

import csv
import io
import logging
import threading
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from .fields import ALL_FIELDS
from .performance import Performance, auction_ratio
from .scanner import AuctionScanner, ScanBusyError
from .scheduler import AuctionSurgeScheduler
from .store import AuctionSurgeStore
from .strategy import compile_strategy

logger = logging.getLogger(__name__)

MAX_EXPORT_DAYS = 400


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
        self.scanner = AuctionScanner(self.store)
        self.performance = Performance(self.store, market_factory)
        self.scheduler = AuctionSurgeScheduler(self.store, self.scanner, self.performance)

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
                        "partial": False,
                        "strategy": None, "stats": {}, "perf": {}, "source": "none"}
            day = date.fromisoformat(all_dates[0]["date"])

        sid = strategy_id or self.store.load_settings()["strategy_id"]
        record = self.store.read_picks(day)
        record_sid = (record or {}).get("strategy", {}).get("id")
        items: list[dict[str, Any]]
        if record is not None and record_sid == sid and not recompute:
            items = [dict(i) for i in record.get("items") or []]
            strategy = record.get("strategy")
            source = "official"
        else:
            strategy = self.store.get_strategy(sid)
            if strategy is None:
                raise KeyError(sid)
            rows = self.store.read_snapshot(day)
            if rows is None:
                items, source = [], "no_snapshot"
            else:
                items, source = compile_strategy(strategy).run(rows), "recomputed"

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
            "snapshot_meta": self.store.read_snapshot_meta(day),
        }

    def preview(self, strategy: dict[str, Any], day: date | None) -> dict[str, Any]:
        compiled = compile_strategy(strategy)
        if day is None:
            snaps = self.store.snapshot_dates()
            if not snaps:
                return {"date": None, "count": 0, "items": []}
            day = date.fromisoformat(snaps[-1])
        rows = self.store.read_snapshot(day)
        if rows is None:
            return {"date": day.isoformat(), "count": 0, "items": []}
        items = compiled.run(rows)
        return {"date": day.isoformat(), "count": len(items), "items": items[:50]}

    # ------------------------------------------------------------ export
    def export_csv(self, start: date | None, end: date | None,
                   strategy_id: str | None, *, recompute: bool = False) -> str:
        keys = [d["date"] for d in self.dates()]
        keys = sorted(
            k for k in keys
            if (start is None or k >= start.isoformat()) and (end is None or k <= end.isoformat())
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
