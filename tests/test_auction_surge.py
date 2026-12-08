"""竞价异动扩展测试。全部使用假数据源, 不打真实 fuyao。

运行: 见 README「测试」(需要 TSP 后端在 PYTHONPATH, tests/conftest.py 自动加入)。
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.market_time import CN_TZ
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend as auction_surge
from backend import api as surge_api
from backend.fields import normalize_row
from backend.fuyao_auction import AuctionFetcher, is_a_share_stock
from backend.performance import Performance, auction_ratio, combine
from backend.scanner import AuctionScanner, ScanBusyError
from backend.scheduler import AuctionSurgeScheduler
from backend.service import AuctionSurgeService
from backend.store import AuctionSurgeStore
from backend.strategy import (
    PRESETS,
    compile_strategy,
    preset_by_id,
    validate_strategy,
)

D0 = date(2026, 12, 2)  # 周三
D1 = date(2026, 12, 3)  # 周四


def _ts(d: date, hh: int = 9, mm: int = 25) -> int:
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=CN_TZ).timestamp() * 1000)


def _cn(d: date, hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=CN_TZ)


def _item(code: str, **kw) -> dict:
    """默认值满足默认策略「轻度分歧反抽」全部条件。"""
    base = {
        "thscode": code, "ticker": code.split(".")[0], "name": f"股票{code[:6]}",
        "auction_price": 10.0, "auction_pct": -1.2, "auction_volume": 2000,
        "auction_amount": 2_000_000, "auction_unmatched": 100,
        "auction_turnover_pct": 0.02, "auction_yesterday_ratio_pct": 0.5,
        "auction_volume_ratio": 1.2, "pre_close_price": 10.12, "open_price": 10.0,
        "last_price": 10.0, "float_market_cap": 10_000_000_000,
    }
    base.update(kw)
    return base


class FakeFuyaoError(Exception):
    def __init__(self, msg: str, code: str | None = None) -> None:
        super().__init__(msg)
        self.code = code


class FakeClient:
    def __init__(self, items: dict[str, dict], *, ts: int, bad: set[str] = frozenset(),
                 flaky: int = 0, statuses: list[str] | None = None) -> None:
        self.items = items
        self.ts = ts
        self.bad = set(bad)
        self.flaky = flaky
        self.statuses = list(statuses or [])
        self.calls: list[list[str]] = []

    def auction_snapshot(self, codes, stage="final"):
        self.calls.append(list(codes))
        if self.bad & set(codes):
            raise FakeFuyaoError("unknown", code="1002")
        if self.flaky > 0:
            self.flaky -= 1
            raise FakeFuyaoError("timeout")
        status = self.statuses.pop(0) if self.statuses else "ready"
        return {
            "timestamp": self.ts, "auction_phase": "final", "data_status": status,
            "item": [self.items[c] for c in codes if c in self.items],
        }

    def snapshot_all(self):
        return [{"thscode": c} for c in self.items] + [{"thscode": "510300.SH"}], self.ts

    def close(self):
        pass


def _universe(n: int) -> dict[str, dict]:
    out = {}
    for i in range(n):
        code = f"{600000 + i:06d}.SH"
        out[code] = _item(code)
    return out


# ───────────────────────────── strategy ─────────────────────────────

def test_presets_validate_and_match_strategy_table():
    assert [p["id"] for p in PRESETS] == ["preset_standard", "preset_relay", "preset_dip"]
    for p in PRESETS:
        assert validate_strategy(p)["preset"] is True
    relay = preset_by_id("preset_relay")
    assert {"field": "auction_unmatched", "op": "gt", "value": 0.0} in relay["conditions"]
    assert relay["sort"] == {"field": "unmatched_amount", "desc": True}


def test_base_filters_exclude_st_star_bj_suspended_and_cap():
    s = compile_strategy(preset_by_id("preset_standard"))
    good = normalize_row(_item("600001.SH"))
    assert s.match(good)
    assert not s.match(normalize_row(_item("600002.SH", name="*ST测试")))
    assert not s.match(normalize_row(_item("300001.SZ")))
    assert not s.match(normalize_row(_item("301001.SZ")))
    assert not s.match(normalize_row(_item("302001.SZ")))
    assert not s.match(normalize_row(_item("688001.SH")))
    assert not s.match(normalize_row(_item("689009.SH")))
    assert not s.match(normalize_row(_item("920001.BJ")))
    assert not s.match(normalize_row(_item("430001.BJ")))
    assert not s.match(normalize_row(_item("600003.SH", auction_volume=0)))
    assert not s.match(normalize_row(_item("600004.SH", float_market_cap=1e9)))
    assert not s.match(normalize_row(_item("600005.SH", float_market_cap=None)))


def test_between_is_inclusive_and_missing_values_never_match():
    s = compile_strategy(preset_by_id("preset_standard"))
    assert s.match(normalize_row(_item("600001.SH", auction_pct=-2.5)))
    assert s.match(normalize_row(_item("600001.SH", auction_pct=-0.6)))
    assert not s.match(normalize_row(_item("600001.SH", auction_pct=-0.59)))
    assert not s.match(normalize_row(_item("600001.SH", auction_pct=None)))


def test_string_ops_and_validation_errors():
    raw = {"id": "u1", "name": "文本", "base": {},
           "conditions": [{"field": "name", "op": "not_contains", "value": "退"}],
           "sort": {"field": "auction_pct"}}
    s = compile_strategy(raw)
    assert s.match(normalize_row(_item("600001.SH", name="正常")))
    assert not s.match(normalize_row(_item("600001.SH", name="退市整理")))
    with pytest.raises(ValueError):
        validate_strategy({**raw, "conditions": [{"field": "name", "op": "gt", "value": 1}]})
    with pytest.raises(ValueError):
        validate_strategy({**raw, "conditions": [{"field": "nope", "op": "gt", "value": 1}]})
    with pytest.raises(ValueError):
        validate_strategy({**raw, "conditions": [
            {"field": "auction_pct", "op": "between", "value": 5, "value2": 1}]})
    with pytest.raises(ValueError):
        validate_strategy({**raw, "sort": {"field": "name"}})


def test_units_match_real_fuyao_sample():
    """2026-12-03 fuyao 实返样本: 量为手, 额/市值为元, *_pct 为百分数。"""
    pingan = normalize_row({
        "thscode": "000001.SZ", "ticker": "000001", "name": "平安银行",
        "auction_price": 12.18, "auction_pct": 0.578, "auction_volume": 16552,
        "auction_amount": 20160336, "auction_unmatched": -851.06,
        "auction_turnover_pct": 0.0085, "auction_yesterday_ratio_pct": 1.3603,
        "auction_volume_ratio": 0, "pre_close_price": 12.11, "open_price": 12.18,
        "last_price": 12.1, "float_market_cap": 234808788391.1,
    })
    # 竞价量(手) × 100 × 竞价价 = 竞价额(元)
    assert pingan["auction_volume"] * 100 * pingan["auction_price"] == pytest.approx(
        pingan["auction_amount"])
    # 竞价涨幅为百分数
    assert (pingan["auction_price"] / pingan["pre_close_price"] - 1) * 100 == pytest.approx(
        pingan["auction_pct"], abs=1e-3)
    # 竞价换手(%) = 竞价量(股) / 流通股本 (流通市值 / 最新价)
    float_shares = pingan["float_market_cap"] / pingan["last_price"]
    assert pingan["auction_volume"] * 100 / float_shares * 100 == pytest.approx(
        pingan["auction_turnover_pct"], abs=1e-4)
    # 未匹配金额(元) = 未匹配量(手) × 100 × 竞价价
    assert pingan["unmatched_amount"] == pytest.approx(-851.06 * 100 * 12.18)
    # 流通市值按元: 20~200 亿区间外 (2348 亿) 被市值过滤剔除
    base_only = {**preset_by_id("preset_standard"), "conditions": []}
    assert not compile_strategy(base_only).match(pingan)
    assert compile_strategy(base_only).match({**pingan, "float_market_cap": 5e9})


def test_field_meta_money_inputs_in_wan_prices_unscaled():
    from backend.fields import field_meta

    meta = {f["name"]: f for f in field_meta()}
    for name in ("auction_amount", "float_market_cap", "unmatched_amount"):
        assert meta[name]["unit"] == "元"
        assert (meta[name]["input_unit"], meta[name]["input_scale"]) == ("万元", 10_000.0)
    for name in ("auction_price", "pre_close_price", "auction_pct"):
        assert meta[name]["input_scale"] == 1.0
        assert meta[name]["input_unit"] == meta[name]["unit"]


def test_rank_sorts_desc_missing_last_and_limit():
    raw = {"id": "u1", "name": "x", "base": {}, "conditions": [],
           "sort": {"field": "auction_amount", "desc": True}, "limit": 2}
    rows = [normalize_row(_item("600003.SH", auction_amount=None)),
            normalize_row(_item("600001.SH", auction_amount=1)),
            normalize_row(_item("600002.SH", auction_amount=5))]
    out = compile_strategy(raw).run(rows)
    assert [r["thscode"] for r in out] == ["600002.SH", "600001.SH"]
    assert [r["rank"] for r in out] == [1, 2]
    raw["limit"] = None
    assert compile_strategy(raw).run(rows)[-1]["thscode"] == "600003.SH"


def test_filter_5600_rows_is_fast():
    rows = [normalize_row(_item(f"{600000 + i:06d}.SH", auction_pct=(i % 10)))
            for i in range(5600)]
    s = compile_strategy(preset_by_id("preset_standard"))
    t0 = time.perf_counter()
    s.run(rows)
    assert time.perf_counter() - t0 < 0.5


# ───────────────────────────── fetcher ─────────────────────────────

def test_universe_keeps_only_a_share_stocks():
    client = FakeClient(_universe(3), ts=_ts(D1))
    f = AuctionFetcher(lambda: client)
    assert f.load_universe() == sorted(_universe(3))
    assert is_a_share_stock("300750.SZ") and not is_a_share_stock("510300.SH")


def test_fetch_all_bisects_unknown_codes_and_retries_flaky_batch():
    items = _universe(250)
    bad = "600007.SH"
    client = FakeClient(items, ts=_ts(D1), bad={bad}, flaky=1)
    f = AuctionFetcher(lambda: client)
    seen = []
    res = f.fetch_all(sorted(items), on_batch=lambda batch: seen.extend(batch), concurrency=4)
    assert res.failed_batches == 0
    assert res.dropped_codes == [bad]
    assert len(res.rows) == 249 and len(seen) == 249
    # 坏代码被记住, 下次不再请求
    client.calls.clear()
    f.fetch_all(sorted(items), concurrency=1)
    assert all(bad not in c for c in client.calls)


def test_fetch_all_records_failed_batches_without_losing_others():
    items = _universe(200)

    class Half(FakeClient):
        def auction_snapshot(self, codes, stage="final"):
            if "600150.SH" in codes:
                raise FakeFuyaoError("boom")
            return super().auction_snapshot(codes, stage)

    f = AuctionFetcher(lambda: Half(items, ts=_ts(D1)))
    res = f.fetch_all(sorted(items), concurrency=2)
    assert res.failed_batches == 1 and len(res.rows) == 100
    assert res.errors


# ───────────────────────────── scanner ─────────────────────────────

def _scanner(tmp_path: Path, client: FakeClient, now: datetime):
    store = AuctionSurgeStore(tmp_path)
    clock = [now]
    scanner = AuctionScanner(
        store, AuctionFetcher(lambda: client), clock=lambda: clock[0],
        sleep=lambda s: clock.__setitem__(0, clock[0] + timedelta(seconds=1)),
        available=lambda: (True, "ok"),
    )
    return store, scanner


def test_scan_waits_for_ready_then_writes_picks_and_snapshot(tmp_path):
    items = _universe(150)
    items["600010.SH"] = _item("600010.SH", auction_pct=9.9)  # 不满足
    client = FakeClient(items, ts=_ts(D1), statuses=["pending", "pending"])
    store, scanner = _scanner(tmp_path, client, _cn(D1, 9, 25))
    st = scanner.run(trigger="auto", wait_until=_cn(D1, 9, 30))
    assert st["state"] == "done", st
    assert st["counts"]["rows"] == 150 and st["counts"]["hits"] == 15
    assert {"wait_ms", "fetch_ms", "ready_to_pick_ms", "persist_ms"} <= set(st["timings"])
    rec = store.read_picks(D1)
    assert rec["strategy"]["id"] == "preset_standard" and len(rec["items"]) == 15
    assert store.has_snapshot(D1)
    assert len(AuctionSurgeStore(tmp_path).read_snapshot(D1)) == 150
    assert store.read_snapshot_meta(D1)["counts"]["rows"] == 150


def test_scan_accepts_real_final_status_after_open(tmp_path):
    """实测 fuyao 开盘后返回 auction_phase=closed / data_status=final。"""

    class Closed(FakeClient):
        def auction_snapshot(self, codes, stage="final"):
            data = super().auction_snapshot(codes, stage)
            return {**data, "auction_phase": "closed", "data_status": "final"}

    store, scanner = _scanner(tmp_path, Closed(_universe(3), ts=_ts(D1, 14, 30)),
                              _cn(D1, 14, 30))
    assert scanner.run(trigger="manual")["state"] == "done"
    assert len(store.read_picks(D1)["items"]) == 3


def test_scan_gives_up_after_window(tmp_path):
    client = FakeClient(_universe(5), ts=_ts(D1), statuses=["pending"] * 1000)
    _, scanner = _scanner(tmp_path, client, _cn(D1, 9, 29, 55))
    with pytest.raises(Exception, match="未就绪"):
        scanner.run(trigger="auto", wait_until=_cn(D1, 9, 30))
    assert scanner.status()["state"] == "error"


def test_auto_scan_waits_when_stale_final_before_today_ready(tmp_path):
    """9:25 刚过若上游短暂返回昨日 final 缓存, 自动扫描应继续等待今日终态而非误跳过。"""
    items = _universe(10)

    class DelayedToday(FakeClient):
        def __init__(self):
            super().__init__(items, ts=_ts(D1))
            self.probe_calls = 0

        def auction_snapshot(self, codes, stage="final"):
            self.probe_calls += 1
            if self.probe_calls <= 2:
                return {"timestamp": _ts(D0, 15, 0), "auction_phase": "closed",
                        "data_status": "final", "item": [items[c] for c in codes if c in items]}
            return super().auction_snapshot(codes, stage)

    store, scanner = _scanner(tmp_path, DelayedToday(), _cn(D1, 9, 25, 10))
    st = scanner.run(trigger="auto", wait_until=_cn(D1, 9, 30))
    assert st["state"] == "done" and st["date"] == D1.isoformat()
    assert store.read_picks(D1) is not None


def test_auto_scan_skips_stale_data_and_existing_picks_need_force(tmp_path):
    client = FakeClient(_universe(5), ts=_ts(D0))
    store, scanner = _scanner(tmp_path, client, _cn(D1, 9, 25))
    assert scanner.run(trigger="auto")["state"] == "skipped"
    assert store.read_picks(D1) is None
    # 手动执行按接口日期落盘
    assert scanner.run(trigger="manual")["date"] == D0.isoformat()
    assert store.read_picks(D0) is not None
    assert "已出票" in scanner.run(trigger="manual")["message"]
    assert scanner.run(trigger="manual", force=True)["state"] == "done"


def test_scan_is_exclusive(tmp_path):
    _, scanner = _scanner(tmp_path, FakeClient(_universe(2), ts=_ts(D1)), _cn(D1, 9, 25))
    scanner._run_lock.acquire()
    try:
        with pytest.raises(ScanBusyError):
            scanner.run()
    finally:
        scanner._run_lock.release()


# ───────────────────────────── performance ─────────────────────────────

class FakeMarket:
    def __init__(self, records):
        self.records = records
        self.calls = 0

    def get_realtime_stocks(self):
        self.calls += 1
        return self.records, ()


def _perf(tmp_path, now, records, trading=True, calendar=lambda: None):
    store = AuctionSurgeStore(tmp_path)
    market = FakeMarket(records)
    clock = [now]
    perf = Performance(store, lambda: market, clock=lambda: clock[0],
                       is_trading_day=lambda _n: trading, calendar=calendar)
    return store, perf, market, clock


R1 = {"600001.SH": 1.0}  # 竞价价 = 昨收, T+0 与「现价/昨收」相同


def test_t0_is_relative_to_auction_price(tmp_path):
    # 昨收 10, 竞价 10.5, 现价 11 → T+0 = 11/10.5-1; 次日现价 12.1 → 总盈亏 = 12.1/10.5-1
    item = _item("600001.SH", auction_price=10.5, pre_close_price=10.0)
    ratio = {"600001.SH": auction_ratio(item)}
    rec = [{"symbol": "600001.SH", "last_price": 11.0, "prev_close": 10.0,
            "timestamp": _ts(D0, 10)}]
    _, perf, market, clock = _perf(tmp_path, _cn(D0, 10, 0), rec)
    v = perf.evaluate(D0, ["600001.SH"], ratio)["values"]["600001.SH"]
    assert v["t0"] == pytest.approx(11 / 10.5 - 1)
    clock[0] = _cn(D0, 15, 6)
    perf._live = None
    perf.evaluate(D0, ["600001.SH"], ratio)
    market.records = [{"symbol": "600001.SH", "last_price": 12.1, "prev_close": 11.0,
                       "timestamp": _ts(D1, 10)}]
    clock[0] = _cn(D1, 10, 0)
    v = perf.evaluate(D0, ["600001.SH"], ratio)["values"]["600001.SH"]
    assert v["t0"] == pytest.approx(11 / 10.5 - 1)
    assert v["t1"] == pytest.approx(0.1)
    assert v["total"] == pytest.approx(12.1 / 10.5 - 1)
    # 缺竞价价时用 auction_pct 兜底; 都缺则 T+0 为 '-'
    assert auction_ratio({"auction_pct": 5.0}) == pytest.approx(1.05)
    assert auction_ratio({}) is None
    v = perf.evaluate(D0, ["600001.SH"], {})["values"]["600001.SH"]
    assert v["t0"] is None


def test_combine():
    assert combine(None, 0.1) is None
    assert combine(0.1, None) == 0.1
    assert combine(0.1, 0.1) == pytest.approx(0.21)


def test_t0_live_then_t1_pending_then_frozen(tmp_path):
    rec = [{"symbol": "600001.SH", "last_price": 11.0, "prev_close": 10.0,
            "timestamp": _ts(D0, 10)}]
    store, perf, market, clock = _perf(tmp_path, _cn(D0, 9, 0), rec)
    store.write_snapshot(D0, [normalize_row(_item("600001.SH"))], {})
    assert perf.evaluate(D0, ["600001.SH"], R1)["t0_status"] == "pending"
    clock[0] = _cn(D0, 10, 0)
    out = perf.evaluate(D0, ["600001.SH"], R1)
    assert out["t0_status"] == "live" and out["t1_status"] == "pending"
    v = out["values"]["600001.SH"]
    assert v["t0"] == pytest.approx(0.1) and v["t1"] is None and v["total"] == pytest.approx(0.1)
    # 15:05 后读取会先冻结
    clock[0] = _cn(D0, 15, 6)
    perf._live = None
    assert perf.evaluate(D0, ["600001.SH"], R1)["t0_status"] == "frozen"
    assert store.has_closes(D0)
    # 次日盘中: T+1 = 次日实时
    market.records = [{"symbol": "600001.SH", "last_price": 12.1, "prev_close": 11.0,
                       "timestamp": _ts(D1, 10)}]
    clock[0] = _cn(D1, 10, 0)
    out = perf.evaluate(D0, ["600001.SH"], R1)
    v = out["values"]["600001.SH"]
    assert out["t1_date"] == D1.isoformat() and out["t1_status"] == "live"
    assert v["t1"] == pytest.approx(0.1) and v["total"] == pytest.approx(0.21)


def test_live_cache_and_stale_records(tmp_path):
    rec = [{"symbol": "600001.SH", "last_price": 11.0, "prev_close": 10.0, "timestamp": _ts(D0)}]
    _, perf, market, _ = _perf(tmp_path, _cn(D1, 10, 0), rec)
    out = perf.day_pct(D1, {"600001.SH"})
    assert out == ({"600001.SH": None}, "live")  # 昨日戳不算今日实时
    perf.day_pct(D1, {"600001.SH"})
    assert market.calls == 1
    with pytest.raises(RuntimeError):
        perf.freeze(D1)


def test_kline_fallback_when_not_frozen(tmp_path):
    import polars as pl

    for d, close in ((date(2026, 12, 1), 10.0), (D0, 10.5)):
        folder = tmp_path / "kline_daily" / f"date={d.isoformat()}"
        folder.mkdir(parents=True)
        df = pl.DataFrame({"symbol": ["600001.SH"], "close": [close]})
        df.write_parquet(folder / "p.parquet")
    _, perf, _, _ = _perf(tmp_path, _cn(D1, 8, 0), [])
    out = perf.evaluate(D0, ["600001.SH"], R1)
    assert out["t0_status"] == "kline"
    assert out["values"]["600001.SH"]["t0"] == pytest.approx(0.05)
    assert out["t1_date"] == D1.isoformat() and out["t1_status"] == "pending"


def test_next_trading_day_uses_calendar_and_fails_closed_on_gaps(tmp_path):
    mon, tue, wed = date(2026, 11, 30), date(2026, 12, 1), D0
    _, perf, _, _ = _perf(tmp_path, _cn(wed, 10, 0), [])
    # 无日历、本地无周二数据: 周一的 T+1 无法确定, 不能当成周三
    assert perf.next_trading_day(mon) is None
    assert perf.next_trading_day(tue) == wed
    # 有日历: 周二是交易日
    _, perf2, _, _ = _perf(tmp_path, _cn(wed, 10, 0), [], calendar=lambda: {mon, tue, wed})
    assert perf2.next_trading_day(mon) == tue
    # 日历里周二休市
    _, perf3, _, _ = _perf(tmp_path, _cn(wed, 10, 0), [], calendar=lambda: {mon, wed})
    assert perf3.next_trading_day(mon) == wed
    assert perf3.next_trading_day(wed) is None


# ───────────────────────────── scheduler ─────────────────────────────

def test_scheduler_runs_once_when_enabled_and_freezes(tmp_path):
    store = AuctionSurgeStore(tmp_path)
    runs, freezes = [], []
    scanner = SimpleNamespace(
        preload_universe=lambda: ["600001.SH"],
        run=lambda **kw: runs.append(kw),
    )
    perf = SimpleNamespace(freeze=lambda d: freezes.append(d) or 1)
    sch = AuctionSurgeScheduler(store, scanner, perf, is_trading_day=lambda _n: True)
    sch.tick(_cn(D1, 9, 25, 10))
    assert runs == []  # 默认关闭
    store.save_settings({"auto_enabled": True})
    sch._scan_done = None
    sch.tick(_cn(D1, 9, 25, 9))
    assert runs == []  # 9:25:10 之前不触发
    sch.tick(_cn(D1, 9, 25, 10))
    sch.tick(_cn(D1, 9, 25, 11))
    assert len(runs) == 1 and runs[0]["trigger"] == "auto"
    assert runs[0]["wait_until"] == _cn(D1, 9, 30)
    sch.tick(_cn(D1, 15, 5, 1))
    sch.tick(_cn(D1, 15, 5, 2))
    assert freezes == [D1]


def test_scheduler_skips_holiday_and_late_start(tmp_path):
    store = AuctionSurgeStore(tmp_path)
    store.save_settings({"auto_enabled": True})
    runs = []
    scanner = SimpleNamespace(preload_universe=lambda: [], run=lambda **kw: runs.append(kw))
    sch = AuctionSurgeScheduler(store, scanner, SimpleNamespace(freeze=lambda d: 1),
                                is_trading_day=lambda _n: False)
    sch.tick(_cn(D1, 9, 26))
    sch2 = AuctionSurgeScheduler(store, scanner, SimpleNamespace(freeze=lambda d: 1),
                                 is_trading_day=lambda _n: True)
    sch2.tick(_cn(D1, 9, 31))  # 过窗不补扫
    assert runs == []


# ───────────────────────────── API ─────────────────────────────

@pytest.fixture()
def client(tmp_path, monkeypatch):
    svc = AuctionSurgeService(tmp_path, lambda: FakeMarket([]))
    svc.scanner = AuctionScanner(
        svc.store, AuctionFetcher(lambda: FakeClient(_universe(3), ts=_ts(D0))),
        available=lambda: (True, "ok"),
    )
    svc.performance = Performance(svc.store, lambda: FakeMarket([]),
                                  clock=lambda: _cn(D1, 8, 0),
                                  is_trading_day=lambda _n: True, calendar=lambda: None)
    app = FastAPI()
    app.include_router(surge_api.build_router(auction_surge.API_PREFIX,
                                              auction_surge.EXTENSION_ID, lambda: svc))
    with TestClient(app) as c:
        c.svc = svc
        yield c


P = auction_surge.API_PREFIX


def test_setup_registers_only_namespaced_routes():
    from app.extensions.registry import BackendExtensionRegistrar

    registrar = BackendExtensionRegistrar(auction_surge.EXTENSION_ID, api_version=1)
    auction_surge.setup(registrar)
    paths = {r.path for router in registrar.routers for r in router.routes}
    assert f"{P}/picks" in paths
    # 外部扩展包要求接口全部位于 /api/extensions/<id>/ 下
    assert all(p.startswith(f"/api/extensions/{auction_surge.EXTENSION_ID}/") for p in paths)


def test_api_strategy_crud_and_settings(client):
    r = client.get(f"{P}/strategies").json()
    assert r["current"] == "preset_standard" and len(r["items"]) == 3
    new = client.post(f"{P}/strategies", json={
        "name": "我的", "base": {"valid_trade": True},
        "conditions": [{"field": "auction_pct", "op": "gte", "value": 2}],
        "sort": {"field": "auction_pct", "desc": True}}).json()
    assert new["id"].startswith("user_") and new["preset"] is False
    saved = client.put(f"{P}/settings", json={"strategy_id": new["id"]}).json()
    assert saved["strategy_id"] == new["id"]
    assert client.put(f"{P}/settings", json={"strategy_id": "missing"}).status_code == 400
    bad = client.put(f"{P}/strategies/{new['id']}", json={**new, "conditions": [{"field": "x"}]})
    assert bad.status_code == 400
    assert client.delete(f"{P}/strategies/{new['id']}").json() == {"ok": True}
    assert client.get(f"{P}/settings").json()["strategy_id"] == "preset_standard"
    edited = {**preset_by_id("preset_dip"), "name": "改过"}
    assert client.put(f"{P}/strategies/preset_dip", json=edited).json()["name"] == "改过"
    assert client.post(f"{P}/strategies/preset_dip/reset").json()["name"] == "竞价承接低吸"


def test_api_picks_official_vs_recomputed_and_csv(client):
    svc = client.svc
    svc.scanner.run(trigger="manual")
    dates = client.get(f"{P}/dates").json()["items"]
    assert dates == [{"date": D0.isoformat(), "has_snapshot": True, "has_picks": True}]

    r = client.get(f"{P}/picks").json()
    assert r["official"] is True and r["date"] == D0.isoformat() and len(r["items"]) == 3
    assert r["perf"]["t1_date"] == D1.isoformat() and r["items"][0]["t1"] is None

    r2 = client.get(f"{P}/picks", params={"strategy_id": "preset_relay"}).json()
    assert r2["source"] == "recomputed" and r2["record_strategy"]["id"] == "preset_standard"
    assert client.get(f"{P}/picks", params={"strategy_id": "nope"}).status_code == 404
    assert client.get(f"{P}/picks", params={"date": "2026/1/1"}).status_code == 400

    csv_resp = client.get(f"{P}/export.csv")
    assert csv_resp.status_code == 200
    text = csv_resp.content.decode("utf-8")
    assert text.startswith("\ufeff日期") and "正式出票" in text and "T+1(%)" in text
    lines = text.strip().splitlines()
    assert len(lines) == 4 and lines[1].endswith(",-,-,-")

    prev = client.post(f"{P}/strategies/preview",
                       json={"strategy": preset_by_id("preset_standard")}).json()
    assert prev["count"] == 3


def test_share_package_installs_and_seeds_strategies(tmp_path, monkeypatch):
    import io
    import sys
    import zipfile

    import yaml
    from app.extensions.contracts import ExtensionContext
    from app.extensions.packages import ExtensionPackageStore, start_managed_extensions
    from app.extensions.registry import BackendExtensionRegistry

    from backend import share

    monkeypatch.setattr(
        share, "_frontend_bundle",
        lambda: b"export default {id:'custom.auction_surge',apiVersion:1,routes:[]}",
    )
    base_ver = str(share._manifest()["version"]).split("+", 1)[0]
    mine = validate_strategy({**preset_by_id("preset_dip"), "id": "user_mine", "name": "我的策略"})
    name, data = share.build_package(auction_surge.EXTENSION_ID, [mine])
    assert name.startswith(f"auction-surge-{base_ver}_share.") and name.endswith(".zip")

    store = ExtensionPackageStore(tmp_path)
    preview = store.inspect(data)
    assert not preview["errors"], preview["errors"]
    store.install(data, preview["digest"], preview["revision"])

    app = FastAPI()
    registry = BackendExtensionRegistry()
    registry.freeze()
    app.state.extension_registry = registry
    start_managed_extensions(app, ExtensionContext(1, tmp_path, SimpleNamespace(),
                                                   market=FakeMarket([])))
    try:
        with TestClient(app) as c:
            items = c.get(f"{P}/strategies").json()["items"]
            assert items[0]["name"] == "我的策略"
            assert {"preset_standard", "preset_relay", "preset_dip"} <= {i["id"] for i in items}
            # 已安装形态再「分享扩展包」: 复用已安装页面产物, 版本自动抬高, 能再次通过预检
            shared = c.get(f"{P}/share/package")
            assert shared.status_code == 200, shared.text
            with zipfile.ZipFile(io.BytesIO(shared.content)) as zf:
                names = set(zf.namelist())
                doc = yaml.safe_load(zf.read("extension.yaml"))
            assert {"frontend/extension.mjs", "backend/seed_strategies.json",
                    "backend/extension.py"} <= names
            assert doc["version"].startswith(f"{base_ver}+share.")
            assert store.inspect(shared.content)["errors"] == []
    finally:
        for mod in list(sys.modules.values()):
            if getattr(mod, "EXTENSION_ID", None) == auction_surge.EXTENSION_ID:
                svc = getattr(mod, "_service", None)
                if svc is not None and mod is not auction_surge:
                    svc.scheduler.stop()


def test_api_scan_status_and_busy(client):
    assert client.get(f"{P}/scan/status").json()["state"] == "idle"
    client.svc.scanner._run_lock.acquire()
    try:
        assert client.post(f"{P}/scan", json={}).status_code == 409
    finally:
        client.svc.scanner._run_lock.release()
