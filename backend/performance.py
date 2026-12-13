"""T+0 / T+1 / 总盈亏。

口径 (小数制, 0.05 = +5%):
- T+0 = 出票日 ``last_price / auction_price - 1`` (正式开盘后相对竞价价);
  由「现价 / 昨收」与「竞价价 / 昨收」换算, 冻结文件格式不变;
- T+1 = 次一交易日 ``last_price / prev_close - 1`` (其 prev_close 即 T+0 收盘价);
- 总盈亏 = ``(1 + T+0) × (1 + T+1) - 1`` = T+1 现价 / 竞价价 - 1; T+1 未到时等于 T+0。

取值顺序 (某交易日 day):
1. 已冻结 ``closes/<day>.parquet`` → frozen;
2. day == 今天: 09:25 前 → pending (显示 ``-``); 15:05 后先冻结再读;
   盘中走 ``MarketAccess.get_realtime_stocks()`` 实时价 (缓存 10s) → live;
3. day < 今天且未冻结 (当天 15:05 程序未运行) → 本地日 K 收盘价兜底 → kline;
4. 其余 → pending。
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from pathlib import Path
from typing import Any

import polars as pl
from app.market_time import cn_now

from .fields import to_float
from .scanner import ts_to_cn_date
from .store import AuctionSurgeStore

logger = logging.getLogger(__name__)

LIVE_CACHE_TTL_S = 10.0
SESSION_START = dt_time(9, 25)
FREEZE_AT = dt_time(15, 5)
_KLINE_DIR_RE = re.compile(r"^date=(\d{4}-\d{2}-\d{2})$")


def _pct(last: Any, prev: Any) -> float | None:
    last_f, prev_f = to_float(last), to_float(prev)
    if last_f is None or prev_f is None or last_f <= 0 or prev_f <= 0:
        return None
    return last_f / prev_f - 1.0


def auction_ratio(item: dict[str, Any]) -> float | None:
    """竞价价 / 昨收。缺价格时用 ``auction_pct`` (%) 兜底。"""
    price, prev = to_float(item.get("auction_price")), to_float(item.get("pre_close_price"))
    if price is not None and prev is not None and price > 0 and prev > 0:
        return price / prev
    pct = to_float(item.get("auction_pct"))
    return 1.0 + pct / 100.0 if pct is not None and pct > -100 else None


def from_auction(pct_vs_prev: float | None, ratio: float | None) -> float | None:
    """把「现价 / 昨收 - 1」换成「现价 / 竞价价 - 1」。"""
    if pct_vs_prev is None or ratio is None or ratio <= 0:
        return None
    return (1.0 + pct_vs_prev) / ratio - 1.0


def combine(t0: float | None, t1: float | None) -> float | None:
    if t0 is None:
        return None
    if t1 is None:
        return t0
    return (1.0 + t0) * (1.0 + t1) - 1.0


def default_calendar() -> set[date] | None:
    """fuyao 交易日历 (近一年, 含今天)。fuyao 未启用或失败 → None。"""
    try:
        from app.data_providers import custom as custom_sources

        if not custom_sources.is_custom_provider("fuyao"):
            return None
        days = custom_sources.get_provider("fuyao").trading_days()
    except Exception:  # noqa: BLE001
        return None
    return {d for d in days if isinstance(d, date)} if days else None


def default_is_trading_day(now: datetime) -> bool:
    if now.isoweekday() > 5:
        return False
    try:
        from app.services import trading_day

        verdict = trading_day.is_trading_day(now)
    except Exception:  # noqa: BLE001 — 探针失败按工作日近似
        return True
    return True if verdict is None else bool(verdict)


class Performance:
    def __init__(
        self,
        store: AuctionSurgeStore,
        market_factory: Callable[[], Any],
        *,
        clock: Callable[[], datetime] = cn_now,
        is_trading_day: Callable[[datetime], bool] = default_is_trading_day,
        calendar: Callable[[], set[date] | None] = default_calendar,
    ) -> None:
        self.store = store
        self._market_factory = market_factory
        self._clock = clock
        self._is_trading_day = is_trading_day
        self._calendar = calendar
        self._calendar_cache: tuple[date, set[date] | None] | None = None
        self._lock = threading.Lock()
        self._live: tuple[float, date, dict[str, dict[str, Any]]] | None = None

    # ------------------------------------------------------------ realtime
    def _realtime_today(self) -> dict[str, dict[str, Any]]:
        """全市场实时 {symbol: {last_price, prev_close, pct}}; 非今日戳的记录丢弃。"""
        today = self._clock().date()
        with self._lock:
            cached = self._live
        if (
            cached is not None
            and cached[1] == today
            and time.monotonic() - cached[0] < LIVE_CACHE_TTL_S
        ):
            return cached[2]
        # 网络请求不持锁; 并发读最多多拉一次, 结果原子替换
        market = self._market_factory()
        if market is None:
            raise RuntimeError("实时行情不可用")
        records, _ = market.get_realtime_stocks()
        out: dict[str, dict[str, Any]] = {}
        for rec in records or []:
            if not isinstance(rec, dict):
                continue
            sym = str(rec.get("symbol") or "").strip().upper()
            if not sym:
                continue
            ts_raw = to_float(rec.get("timestamp"))
            ts_day = ts_to_cn_date(int(ts_raw)) if ts_raw else None
            if ts_day is not None and ts_day != today:
                continue
            out[sym] = {
                "symbol": sym,
                "last_price": to_float(rec.get("last_price")),
                "prev_close": to_float(rec.get("prev_close")),
                "pct": _pct(rec.get("last_price"), rec.get("prev_close")),
            }
        with self._lock:
            self._live = (time.monotonic(), today, out)
        return out

    def freeze(self, day: date | None = None) -> int:
        """把今天的全市场实时价冻结为收盘值; 返回条数。数据非今日时抛错。"""
        today = self._clock().date()
        day = day or today
        if day != today:
            raise ValueError("只能冻结今天的收盘值")
        with self._lock:
            self._live = None  # 冻结必须用最新一次快照
        rows = list(self._realtime_today().values())
        if not rows:
            raise RuntimeError("实时行情为空或非今日数据, 未冻结")
        meta = {"date": day.isoformat(),
                "frozen_at": self._clock().replace(microsecond=0).isoformat(),
                "count": len(rows)}
        self.store.write_closes(day, rows, meta)
        return len(rows)

    # ------------------------------------------------------------ kline 兜底
    def _kline_root(self) -> Path:
        return self.store.data_dir / "kline_daily"

    def _kline_days(self) -> list[date]:
        try:
            names = os.listdir(self._kline_root())
        except OSError:
            return []
        out = []
        for n in names:
            m = _KLINE_DIR_RE.match(n)
            if m:
                try:
                    out.append(date.fromisoformat(m.group(1)))
                except ValueError:
                    continue
        return sorted(out)

    def _kline_closes(self, day: date, symbols: set[str]) -> dict[str, float]:
        folder = self._kline_root() / f"date={day.isoformat()}"
        files = sorted(folder.glob("*.parquet")) if folder.is_dir() else []
        if not files:
            return {}
        try:
            df = (
                pl.concat([pl.scan_parquet(f).select(["symbol", "close"]) for f in files])
                .filter(pl.col("symbol").is_in(list(symbols)))
                .collect()
            )
        except Exception:  # noqa: BLE001
            return {}
        return {
            s: c for s, c in zip(df["symbol"].to_list(), df["close"].to_list(), strict=True)
            if c is not None
        }

    def _kline_pct(self, day: date, symbols: set[str]) -> dict[str, float | None]:
        days = self._kline_days()
        if day not in days:
            return {}
        prev = [d for d in days if d < day]
        if not prev:
            return {}
        cur = self._kline_closes(day, symbols)
        before = self._kline_closes(prev[-1], symbols)
        return {s: _pct(cur.get(s), before.get(s)) for s in symbols if s in cur}

    # ------------------------------------------------------------ 交易日
    def known_trading_days(self) -> list[date]:
        days = set(self._kline_days())
        for key in self.store.snapshot_dates() + self.store.close_dates():
            days.add(date.fromisoformat(key))
        return sorted(days)

    def _calendar_days(self) -> set[date] | None:
        today = self._clock().date()
        if self._calendar_cache is not None and self._calendar_cache[0] == today:
            return self._calendar_cache[1]
        try:
            days = self._calendar()
        except Exception:  # noqa: BLE001 — 日历不可用时退回本地交易日
            days = None
        self._calendar_cache = (today, days or None)
        return self._calendar_cache[1]

    def today(self) -> date:
        return self._clock().date()

    def next_trading_day(self, day: date) -> date | None:
        """次一交易日 (≤ 今天)。按实际交易日, 无法确定时返回 None (显示 '-')。"""
        today = self._clock().date()
        calendar = self._calendar_days()
        if calendar and day >= min(calendar):
            later = sorted(d for d in calendar if day < d <= today)
            return later[0] if later else None
        later = [d for d in self.known_trading_days() if d > day]
        if later:
            return later[0]
        if today <= day or not self._is_trading_day(self._clock()):
            return None
        # 无日历且本地缺中间交易日数据: 中间有工作日就无法确定是否交易日, fail-closed
        gap = (today - day).days
        for i in range(1, gap):
            if (day + timedelta(days=i)).isoweekday() <= 5:
                return None
        return today

    # ------------------------------------------------------------ 单日涨跌
    def day_pct(self, day: date, symbols: set[str]) -> tuple[dict[str, float | None], str]:
        frozen = self.store.read_closes(day, symbols)
        if frozen is not None:
            missing = {s for s in symbols if frozen.get(s) is None}
            if missing and day < self._clock().date():
                fallback = self._kline_pct(day, missing)
                if fallback:
                    frozen = {**frozen, **{s: v for s, v in fallback.items() if v is not None}}
            return frozen, "frozen"
        now = self._clock()
        today = now.date()
        if day == today:
            if now.time() < SESSION_START:
                return {}, "pending"
            if now.time() >= FREEZE_AT:
                try:
                    self.freeze(today)
                    frozen = self.store.read_closes(day, symbols)
                    if frozen is not None:
                        return frozen, "frozen"
                except Exception as exc:  # noqa: BLE001 — 冻结失败退回实时
                    logger.warning("auction_surge: 收盘冻结失败: %s", exc)
            try:
                live = self._realtime_today()
            except Exception as exc:  # noqa: BLE001
                logger.warning("auction_surge: 实时行情读取失败: %s", exc)
                return {}, "error"
            return {s: (live.get(s) or {}).get("pct") for s in symbols}, "live"
        if day < today:
            data = self._kline_pct(day, symbols)
            return data, ("kline" if data else "missing")
        return {}, "pending"

    def evaluate(
        self, day: date, symbols: list[str], auction_ratio: dict[str, float | None],
    ) -> dict[str, Any]:
        """``auction_ratio[s]`` = 竞价价 / 昨收; 缺失时 T+0 为 None (显示 '-')。"""
        syms = set(symbols)
        if not syms:
            return {"t0_status": "empty", "t1_status": "empty", "t1_date": None, "values": {}}
        t0_map, t0_status = self.day_pct(day, syms)
        d1 = self.next_trading_day(day)
        if d1 is None:
            t1_map, t1_status = {}, "pending"
        else:
            t1_map, t1_status = self.day_pct(d1, syms)
        values = {}
        for s in symbols:
            t0, t1 = from_auction(t0_map.get(s), auction_ratio.get(s)), t1_map.get(s)
            values[s] = {"t0": t0, "t1": t1, "total": combine(t0, t1)}
        return {
            "t0_status": t0_status,
            "t1_status": t1_status,
            "t1_date": d1.isoformat() if d1 else None,
            "values": values,
        }
