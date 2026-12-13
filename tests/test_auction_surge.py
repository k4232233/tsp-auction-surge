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
    """默认值满足默认策略「强势行业补涨低吸」所需竞价字段 (含单行单元测试增强字段)。"""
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


def _enriched_item(code: str, **kw) -> dict:
    """带本地增强字段的行, 默认满足默认策略「行业+概念双共振低吸」。"""
    row = normalize_row(_item(code))
    row.update({
        "industry": "半导体",
        "ind_open_avg": 0.4,
        "ind_rel_open": 0.5,
        "rel_ind_open": -1.6,
        "ind_strong_n": 3.0,
        "top_concept": "光刻机",
        "concept_open_avg": 0.6,
        "concept_rel_open": 0.7,
        "rel_concept_open": -1.8,
        "concept_mean_rel_open": 0.4,
        "concept_strong_n": 3.0,
        "prev_pct": 1.5,
        "ret_3d": 1.0,
        "ret_5d": 2.0,
        "ret_20d": 8.0,
        "ma20_bias": 3.0,
        "prev_turnover": 3.2,
        "prev_amp": 3.5,
        "prev_close_pos": 0.72,
        "prev_amount": 250_000_000.0,
        "prev_limit_ups": 0.0,
        "prev2_limit_ups": 0.0,
        "lu_20d": 1.0,
        "calc_vol_ratio": 2.1,
        "alpha_score": 74.0,
        "signal_tags": "强势补涨",
    })
    row.update(kw)
    return row


def _seed_local_env(root: Path, codes: list[str], target_day: date, *, weak_n: int = 5) -> None:
    """写入最小化的 ext_hy_ths、ext_gn_ths 与 kline_daily_enriched 供本地增强端到端测试。"""
    import polars as pl

    hy_dir = root / "ext_data" / "ext_hy_ths"
    hy_dir.mkdir(parents=True, exist_ok=True)
    weak_codes = [f"{609000 + i:06d}.SH" for i in range(weak_n)]
    all_codes = list(codes) + weak_codes
    pl.DataFrame({
        "symbol": all_codes,
        "所属同花顺行业": ["半导体"] * len(codes) + ["银行"] * weak_n,
    }).write_parquet(hy_dir / "part.parquet")

    gn_dir = root / "ext_data" / "ext_gn_ths"
    gn_dir.mkdir(parents=True, exist_ok=True)
    # 保证干净题材「光刻机」满足 8~150 只要求, 同时混入宽基噪声「融资融券」检验清洗逻辑
    gn_syms = list(all_codes)
    gn_vals = ["光刻机;融资融券"] * len(codes) + ["融资融券"] * weak_n
    extra_pad = max(0, 8 - len(codes))
    for i in range(extra_pad):
        gn_syms.append(f"{608000 + i:06d}.SH")
        gn_vals.append("光刻机;融资融券")
    pl.DataFrame({
        "symbol": gn_syms,
        "所属概念": gn_vals,
    }).write_parquet(gn_dir / "part.parquet")

    # 写入 target_day 之前 5 个交易日的 kline_daily_enriched
    kroot = root / "kline_daily_enriched"
    for offset in range(5, 0, -1):
        d = target_day - timedelta(days=offset)
        folder = kroot / f"date={d.isoformat()}"
        folder.mkdir(parents=True, exist_ok=True)
        pl.DataFrame({
            "symbol": all_codes,
            "date": [d] * len(all_codes),
            "open": [10.0] * len(all_codes),
            "high": [10.2] * len(all_codes),
            "low": [9.9] * len(all_codes),
            "close": [10.12 if offset == 1 else 10.0] * len(all_codes),
            "volume": [200_000.0] * len(all_codes),
            "amount": [250_000_000.0] * len(all_codes),
            "turnover_rate": [3.0] * len(all_codes),
            "consecutive_limit_ups": [0] * len(all_codes),
        }).write_parquet(folder / "part.parquet")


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
    assert [p["id"] for p in PRESETS] == [
        "preset_sector_dip",
        "preset_v2_median_dip",
        "preset_dragon_dip",
        "preset_zt_pullback",
        "preset_yang_wash",
        "preset_dragon_surge",
        "preset_relay_turn",
        "preset_mainline_surge",
    ]
    for p in PRESETS:
        assert validate_strategy(p)["preset"] is True
    v2 = preset_by_id("preset_v2_median_dip")
    assert v2["name"] == "中位主线广度精选"
    assert {"field": "ind_rel_median", "op": "gte", "value": 0.15} in v2["conditions"]
    assert {"field": "concept_rel_median", "op": "gte", "value": 0.15} in v2["conditions"]
    assert {"field": "concept_red_ratio", "op": "gte", "value": 50.0} in v2["conditions"]
    assert {"field": "rel_ind_median", "op": "lte", "value": -0.8} in v2["conditions"]
    assert v2["sort"] == {"field": "rel_concept_median", "desc": False}
    ddip = preset_by_id("preset_dragon_dip")
    assert ddip["name"] == "主线真龙多头低吸"
    assert {"field": "lu_20d", "op": "gte", "value": 1.0} in ddip["conditions"]
    assert {
        "field": "ma20_bias", "op": "between", "value": 0.0, "value2": 20.0,
    } in ddip["conditions"]
    assert ddip["sort"] == {"field": "rel_concept_median", "desc": False}
    dsurge = preset_by_id("preset_dragon_surge")
    assert dsurge["name"] == "超强龙头·顺风加速"
    assert dsurge["base"]["exclude_star_bj"] is False
    assert {"field": "mkt_red_ratio", "op": "gte", "value": 55.0} in dsurge["conditions"]
    assert {"field": "prev_lu_open_prem", "op": "gte", "value": 1.0} in dsurge["conditions"]
    assert {"field": "touch_lu_10d", "op": "gte", "value": 1.0} in dsurge["conditions"]
    # 验证顺风龙头允许创业板 (30x), 同时剔除科创 (688/689) 与北交 (.BJ)
    ds_compiled = compile_strategy(dsurge)
    ds_base_row = _enriched_item(
        "300750.SZ",
        auction_pct=2.0,
        float_market_cap=5e9,
        prev_amount=3e8,
        mkt_red_ratio=62.0,
        prev_lu_open_prem=2.1,
        touch_lu_10d=1.0,
        ret_10d=18.5,
        ma5_ma20_spread=4.2,
        concept_rel_median=0.45,
        concept_red_ratio=70.0,
    )
    assert ds_compiled.match(ds_base_row)
    assert not ds_compiled.match({**ds_base_row, "thscode": "688001.SH", "ticker": "688001"})
    assert not ds_compiled.match({**ds_base_row, "thscode": "689009.SH", "ticker": "689009"})
    assert not ds_compiled.match({**ds_base_row, "thscode": "920001.BJ", "ticker": "920001"})
    assert not ds_compiled.match({**ds_base_row, "mkt_red_ratio": 48.0})
    zt = preset_by_id("preset_zt_pullback")
    assert zt["sort"] == {"field": "rel_concept_open", "desc": False}
    mainline = preset_by_id("preset_mainline_surge")
    assert {"field": "auction_unmatched", "op": "gt", "value": 0.0} in mainline["conditions"]
    assert mainline["sort"] == {"field": "alpha_score", "desc": True}


def test_base_filters_exclude_st_star_bj_suspended_and_cap():
    s = compile_strategy(preset_by_id("preset_sector_dip"))
    good = _enriched_item("600001.SH")
    assert s.match(good)
    assert not s.match(_enriched_item("600002.SH", name="*ST测试"))
    assert not s.match(_enriched_item("300001.SZ"))
    assert not s.match(_enriched_item("301001.SZ"))
    assert not s.match(_enriched_item("302001.SZ"))
    assert not s.match(_enriched_item("688001.SH"))
    assert not s.match(_enriched_item("689009.SH"))
    assert not s.match(_enriched_item("920001.BJ"))
    assert not s.match(_enriched_item("430001.BJ"))
    assert not s.match(_enriched_item("600003.SH", auction_volume=0))
    assert not s.match(_enriched_item("600004.SH", float_market_cap=1e9))
    assert not s.match(_enriched_item("600005.SH", float_market_cap=None))


def test_between_is_inclusive_and_missing_values_never_match():
    s = compile_strategy(preset_by_id("preset_sector_dip"))
    assert s.match(_enriched_item("600001.SH", auction_pct=-3.5))
    assert s.match(_enriched_item("600001.SH", auction_pct=0.5))
    assert not s.match(_enriched_item("600001.SH", auction_pct=0.51))
    assert not s.match(_enriched_item("600001.SH", auction_pct=None))


def test_string_ops_and_validation_errors():
    raw = {"id": "u1", "name": "文本", "base": {},
           "conditions": [
               {"field": "name", "op": "not_contains", "value": "退"},
               {"field": "signal_tags", "op": "contains_any", "value": "首板弱转强,断板反包"},
           ],
           "sort": {"field": "auction_pct"}}
    s = compile_strategy(raw)
    assert s.match(_enriched_item("600001.SH", name="正常", signal_tags="首板弱转强,主线共振"))
    assert s.match(_enriched_item("600001.SH", name="正常", signal_tags="断板反包"))
    assert not s.match(_enriched_item("600001.SH", name="正常", signal_tags="强势补涨"))
    assert not s.match(_enriched_item("600001.SH", name="退市整理", signal_tags="首板弱转强"))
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
    # 流通市值按元: 30~600 亿区间外 (2348 亿) 被市值过滤剔除
    base_only = {**preset_by_id("preset_sector_dip"), "conditions": []}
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
    rows = [_enriched_item(f"{600000 + i:06d}.SH", auction_pct=(i % 10) - 4)
            for i in range(5600)]
    s = compile_strategy(preset_by_id("preset_sector_dip"))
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
    # 制造强行业(半导体均涨>+0.3%)与弱行业(银行)对比, 并让前 15 只相对行业折价 <= -1.0%
    for i in range(15):
        code = f"{600000 + i:06d}.SH"
        items[code] = _item(code, auction_pct=-1.2)
    for i in range(15, 150):
        code = f"{600000 + i:06d}.SH"
        items[code] = _item(code, auction_pct=1.8)
    for i in range(40):
        code = f"{609000 + i:06d}.SH"
        items[code] = _item(code, auction_pct=-2.0)
    _seed_local_env(tmp_path, [f"{600000 + i:06d}.SH" for i in range(150)], D1, weak_n=40)
    client = FakeClient(items, ts=_ts(D1), statuses=["pending", "pending"])
    store, scanner = _scanner(tmp_path, client, _cn(D1, 9, 25))
    st = scanner.run(trigger="auto", wait_until=_cn(D1, 9, 30))
    assert st["state"] == "done", st
    assert st["counts"]["rows"] == 190 and st["counts"]["hits"] == 8
    assert {"wait_ms", "fetch_ms", "ready_to_pick_ms", "persist_ms"} <= set(st["timings"])
    rec = store.read_picks(D1)
    assert rec["strategy"]["id"] == "preset_sector_dip" and len(rec["items"]) == 8
    assert rec["items"][0]["industry"] == "半导体"
    assert "强势补涨" in rec["items"][0]["signal_tags"]
    assert store.has_snapshot(D1)
    assert len(AuctionSurgeStore(tmp_path).read_snapshot(D1)) == 190
    assert store.read_snapshot_meta(D1)["counts"]["rows"] == 190


def test_scan_accepts_real_final_status_after_open(tmp_path):
    """实测 fuyao 开盘后返回 auction_phase=closed / data_status=final。"""
    items = _universe(3)
    for i in range(5):
        items[f"60900{i}.SH"] = _item(f"60900{i}.SH", auction_pct=-2.0)
    # 加 10 只半导体高开股撑起行业均值, 让前 3 只满足相对行业折价
    semi_codes = [f"{600000 + i:06d}.SH" for i in range(13)]
    for i in range(3, 13):
        items[f"{600000 + i:06d}.SH"] = _item(f"{600000 + i:06d}.SH", auction_pct=1.8)
    _seed_local_env(tmp_path, semi_codes, D1)

    class Closed(FakeClient):
        def auction_snapshot(self, codes, stage="final"):
            data = super().auction_snapshot(codes, stage)
            return {**data, "auction_phase": "closed", "data_status": "final"}

    store, scanner = _scanner(tmp_path, Closed(items, ts=_ts(D1, 14, 30)),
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
    # 早于日历起始日: 不误把日历首日当成次一交易日 (fail-closed)
    old_day = date(2025, 1, 2)
    assert perf3.next_trading_day(old_day) is None


# ───────────────────────────── scheduler ─────────────────────────────

def test_scheduler_runs_once_when_enabled_and_freezes(tmp_path):
    store = AuctionSurgeStore(tmp_path)
    preloads, runs, baselines, freezes = [], [], [], []
    scanner = SimpleNamespace(
        preload_universe=lambda: preloads.append(True) or ["600001.SH"],
        capture_baseline_920=lambda: baselines.append(True) or 1,
        run=lambda **kw: runs.append(kw),
    )
    perf = SimpleNamespace(freeze=lambda d: freezes.append(d) or 1)
    sch = AuctionSurgeScheduler(store, scanner, perf, is_trading_day=lambda _n: True)
    sch.tick(_cn(D1, 9, 25, 10))
    assert runs == [] and baselines == [] and preloads == []  # 默认关闭
    store.save_settings({"auto_enabled": True})
    sch._scan_done = None
    sch.tick(_cn(D1, 9, 19, 29))
    assert preloads == []  # 09:19:30 之前不预热
    sch.tick(_cn(D1, 9, 19, 30))
    assert len(preloads) == 1 and baselines == []  # 09:19:30 错峰预热, 尚未到 9:20:10
    sch.tick(_cn(D1, 9, 20, 10))
    sch.tick(_cn(D1, 9, 20, 15))
    assert len(baselines) == 1  # 9:20:10 只采集一次基线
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
    runs, baselines = [], []
    scanner = SimpleNamespace(
        preload_universe=lambda: [],
        capture_baseline_920=lambda: baselines.append(True) or 1,
        run=lambda **kw: runs.append(kw),
    )
    sch = AuctionSurgeScheduler(store, scanner, SimpleNamespace(freeze=lambda d: 1),
                                is_trading_day=lambda _n: False)
    sch.tick(_cn(D1, 9, 26))
    sch2 = AuctionSurgeScheduler(store, scanner, SimpleNamespace(freeze=lambda d: 1),
                                 is_trading_day=lambda _n: True)
    sch2.tick(_cn(D1, 9, 21, 0))  # 过 09:21 窗口不再补采 9:20 基线, 避免失真
    assert baselines == []
    sch2.tick(_cn(D1, 9, 31))  # 过窗不补扫
    assert runs == []


# ───────────────────────────── API ─────────────────────────────

@pytest.fixture()
def client(tmp_path, monkeypatch):
    items = _universe(3)
    semi_codes = [f"{600000 + i:06d}.SH" for i in range(13)]
    for i in range(3, 13):
        items[f"{600000 + i:06d}.SH"] = _item(f"{600000 + i:06d}.SH", auction_pct=1.8)
    for i in range(5):
        items[f"60900{i}.SH"] = _item(f"60900{i}.SH", auction_pct=-2.0)
    _seed_local_env(tmp_path, semi_codes, D0)
    svc = AuctionSurgeService(tmp_path, lambda: FakeMarket([]))
    svc.scanner = AuctionScanner(
        svc.store, AuctionFetcher(lambda: FakeClient(items, ts=_ts(D0))),
        enricher=svc.enricher,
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
    assert f"{P}/strategies/backtest" in paths
    # 外部扩展包要求接口全部位于 /api/extensions/<id>/ 下
    assert all(p.startswith(f"/api/extensions/{auction_surge.EXTENSION_ID}/") for p in paths)


def test_api_strategy_crud_and_settings(client):
    r = client.get(f"{P}/strategies").json()
    assert r["current"] == "preset_sector_dip" and len(r["items"]) == 8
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
    assert client.get(f"{P}/settings").json()["strategy_id"] == "preset_sector_dip"
    edited = {**preset_by_id("preset_yang_wash"), "name": "改过"}
    assert client.put(f"{P}/strategies/preset_yang_wash", json=edited).json()["name"] == "改过"
    assert client.post(f"{P}/strategies/preset_yang_wash/reset").json()["name"] == "强阳洗盘承接"


def test_api_picks_official_vs_recomputed_and_csv(client):
    svc = client.svc
    svc.scanner.run(trigger="manual")
    dates = client.get(f"{P}/dates").json()["items"]
    assert dates == [{"date": D0.isoformat(), "has_snapshot": True, "has_picks": True}]

    r = client.get(f"{P}/picks").json()
    assert r["official"] is True and r["date"] == D0.isoformat() and len(r["items"]) == 3
    assert r["market_summary"]["has_industry"] is True
    assert r["market_summary"]["has_concept"] is True
    assert r["market_summary"]["has_kline"] is True
    assert r["market_summary"]["top_concepts"][0]["name"] == "光刻机"
    assert r["items"][0]["top_concept"] == "光刻机"
    assert r["perf"]["t1_date"] == D1.isoformat() and r["items"][0]["t1"] is None

    r2 = client.get(f"{P}/picks", params={"strategy_id": "preset_mainline_surge"}).json()
    assert r2["source"] == "recomputed" and r2["record_strategy"]["id"] == "preset_sector_dip"
    assert client.get(f"{P}/picks", params={"strategy_id": "nope"}).status_code == 404
    assert client.get(f"{P}/picks", params={"date": "2026/1/1"}).status_code == 400

    csv_resp = client.get(f"{P}/export.csv")
    assert csv_resp.status_code == 200
    text = csv_resp.content.decode("utf-8")
    assert text.startswith("\ufeff日期") and "正式出票" in text and "T+1(%)" in text
    lines = text.strip().splitlines()
    assert len(lines) == 4 and lines[1].endswith(",-,-,-")

    # 超过 1 年 (365 自然日) 前的历史记录不纳入 CSV 导出 (即便显式传入更早 start)
    old_day = D1 - timedelta(days=366)
    svc.store.write_picks(old_day, {
        "date": old_day.isoformat(), "picked_at": _cn(old_day, 9, 25).isoformat(),
        "trigger": "manual", "strategy": preset_by_id("preset_sector_dip"),
        "items": [{**_enriched_item("600001.SH"), "rank": 1}],
        "universe": 1, "rows": 1, "partial": False,
    })
    csv_old = client.get(
        f"{P}/export.csv", params={"start": old_day.isoformat()},
    ).content.decode("utf-8")
    assert old_day.isoformat() not in csv_old and D0.isoformat() in csv_old

    prev = client.post(f"{P}/strategies/preview",
                       json={"strategy": preset_by_id("preset_sector_dip")}).json()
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
    mine = validate_strategy(
        {**preset_by_id("preset_yang_wash"), "id": "user_mine", "name": "我的策略"}
    )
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
            assert {
                "preset_sector_dip", "preset_v2_median_dip", "preset_dragon_dip",
                "preset_zt_pullback", "preset_yang_wash", "preset_dragon_surge",
                "preset_relay_turn", "preset_mainline_surge",
            } <= {i["id"] for i in items}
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


# ───────────────────────── v1.1 增强与回测测试 ─────────────────────────

def test_multi_signals_are_non_exclusive_and_include_920_delta():
    from backend.enrich import compute_signals

    # 同时命中 首板弱转强 + 竞价弱转强 + 大单抢筹 + 放量点火, 且已精简的冗余标签不再触发
    row = _enriched_item(
        "600001.SH",
        auction_pct=2.5,
        prev_limit_ups=1.0,
        prev_turnover=8.0,
        ret_20d=15.0,
        ind_rel_open=0.8,
        ind_strong_n=4.0,
        auction_amount=8_000_000.0,
        unmatched_amount=6_000_000.0,
        calc_vol_ratio=12.0,
        auction_delta_pct=1.4,
        auction_amt_mult=1.8,
    )
    labels = [s["label"] for s in compute_signals(row)]
    assert {"首板弱转强", "竞价弱转强", "大单抢筹", "放量点火"} <= set(labels)
    assert not ({"主线共振", "涨停回踩", "强阳洗盘"} & set(labels))

    # 竞价强转弱压制首板弱转强/大单抢筹/放量点火并给出风控警示
    dump_row = {**row, "auction_delta_pct": -1.5}
    dump_labels = [s["label"] for s in compute_signals(dump_row)]
    assert "竞价强转弱" in dump_labels
    assert not ({"首板弱转强", "大单抢筹", "放量点火"} & set(dump_labels))

    # 新增风控: 大单压盘 (未匹配 <= -500万) 与 高位破位 (20日 >= 25% 且 MA20偏离 <= 0%)
    risk_row = _enriched_item(
        "600002.SH",
        auction_pct=-1.0,
        unmatched_amount=-6_000_000.0,
        ret_20d=28.0,
        ma20_bias=-0.5,
    )
    risk_labels = [s["label"] for s in compute_signals(risk_row)]
    assert {"大单压盘", "高位破位"} <= set(risk_labels)


def test_store_migrates_v1_strategies_preserving_custom(tmp_path):
    import json

    store = AuctionSurgeStore(tmp_path)
    store.root.mkdir(parents=True, exist_ok=True)
    custom = {
        "id": "user_keep", "name": "我的自选策略", "description": "", "preset": False,
        "base": {"exclude_st": True, "valid_trade": True,
                 "float_cap": {"enabled": False, "min": None, "max": None},
                 "exclude_star_bj": False},
        "conditions": [{"field": "auction_pct", "op": "gte", "value": 1.0}],
        "sort": {"field": "auction_pct", "desc": True}, "limit": 10,
    }
    legacy = {**custom, "id": "preset_standard", "name": "旧预设", "preset": True}
    (store.root / "strategies.json").write_text(
        json.dumps({"version": 1, "items": [legacy, custom]}), encoding="utf-8",
    )
    (store.root / "settings.json").write_text(
        json.dumps({"auto_enabled": True, "strategy_id": "preset_standard"}), encoding="utf-8",
    )
    items = store.list_strategies()
    ids = [i["id"] for i in items]
    assert "user_keep" in ids
    assert "preset_standard" not in ids
    assert "preset_sector_dip" in ids
    assert "preset_v2_median_dip" in ids
    assert "preset_dragon_dip" in ids
    assert "preset_dragon_surge" in ids
    assert store.load_settings()["strategy_id"] == "preset_sector_dip"


def test_capture_baseline_920_computes_delta_on_final_scan(tmp_path):
    live_items = {"600001.SH": _item("600001.SH", auction_pct=0.5, auction_amount=1_000_000)}
    final_items = {"600001.SH": _item("600001.SH", auction_pct=2.1, auction_amount=2_500_000)}

    class StageClient(FakeClient):
        def auction_snapshot(self, codes, stage="final"):
            src = live_items if stage == "live" else final_items
            return {"timestamp": _ts(D1), "auction_phase": "final", "data_status": "ready",
                    "item": [src[c] for c in codes if c in src]}

    store, scanner = _scanner(tmp_path, StageClient(final_items, ts=_ts(D1)), _cn(D1, 9, 20, 10))
    assert scanner.capture_baseline_920() == 1
    assert scanner.run(trigger="manual")["state"] == "done"
    snap = store.read_snapshot(D1)
    assert snap[0]["auction_pct_920"] == pytest.approx(0.5)
    assert snap[0]["auction_delta_pct"] == pytest.approx(1.6)
    assert snap[0]["auction_amt_mult"] == pytest.approx(2.5)


def test_frozen_close_backfills_missing_symbol_from_kline(tmp_path):
    import polars as pl

    store, perf, _, _ = _perf(tmp_path, _cn(D1, 10, 0), [])
    # D0 冻结表里只有 600001.SH, 缺 600002.SH
    store.write_closes(
        D0,
        [{"symbol": "600001.SH", "last_price": 10.5, "prev_close": 10.0, "pct": 0.05}],
        {"date": D0.isoformat()},
    )
    prev_d = D0 - timedelta(days=1)
    for d, c2 in ((prev_d, 10.0), (D0, 10.4)):
        folder = tmp_path / "kline_daily" / f"date={d.isoformat()}"
        folder.mkdir(parents=True, exist_ok=True)
        pl.DataFrame({"symbol": ["600002.SH"], "close": [c2]}).write_parquet(
            folder / "part.parquet"
        )
    data, status = perf.day_pct(D0, {"600001.SH", "600002.SH"})
    assert status == "frozen"
    assert data["600001.SH"] == pytest.approx(0.05)
    assert data["600002.SH"] == pytest.approx(0.04)


def test_backtest_api_runs_on_local_enriched_kline(tmp_path):
    import polars as pl

    # 构造 35 天最小化本地 kline_daily_enriched 验证 /strategies/backtest
    codes = [f"{600000 + i:06d}.SH" for i in range(6)]
    hy_dir = tmp_path / "ext_data" / "ext_hy_ths"
    hy_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"symbol": codes, "所属同花顺行业": ["半导体"] * 6}).write_parquet(
        hy_dir / "part.parquet"
    )
    inst_dir = tmp_path / "instruments"
    inst_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({
        "symbol": codes, "name": [f"股{i}" for i in range(6)], "float_shares": [1e9] * 6,
    }).write_parquet(inst_dir / "instruments.parquet")
    start = date(2026, 9, 1)
    for step in range(36):
        d = start + timedelta(days=step)
        folder = tmp_path / "kline_daily_enriched" / f"date={d.isoformat()}"
        folder.mkdir(parents=True, exist_ok=True)
        pl.DataFrame({
            "symbol": codes, "date": [d] * 6,
            "open": [10.0] * 6, "high": [10.3] * 6, "low": [9.9] * 6, "close": [10.1] * 6,
            "volume": [100_000.0] * 6, "amount": [2e8] * 6,
            "turnover_rate": [3.0] * 6, "consecutive_limit_ups": [0] * 6,
        }).write_parquet(folder / "part.parquet")

    svc = AuctionSurgeService(tmp_path, lambda: FakeMarket([]))
    strat = {
        "id": "u_bt", "name": "回测测试",
        "base": {"exclude_st": True, "valid_trade": True, "exclude_star_bj": True},
        "conditions": [
            {"field": "auction_pct", "op": "between", "value": -3.0, "value2": 3.0},
            {"field": "unmatched_amount", "op": "gt", "value": 0},  # 纯盘口字段会被跳过并提示
        ],
        "sort": {"field": "alpha_score", "desc": True}, "limit": 5,
    }
    res = svc.backtest(strat, max_days=120)
    assert res["total_days"] >= 10
    assert "unmatched_amount" in res["skipped_fields"]
    assert res["d232"]["picks"] > 0
    assert res["d232"]["t0"] is not None


def test_concept_cleaning_clipped_mean_and_dual_resonance_scoring(tmp_path):
    import polars as pl

    from backend.enrich import LocalEnricher, compute_alpha_score

    # 1) 清洗宽基/大杂烩概念与过小概念 (<8只), 仅保留 8~150 只干净细分题材
    codes = [f"{600000 + i:06d}.SH" for i in range(10)]
    weak_codes = [f"{609000 + i:06d}.SH" for i in range(6)]
    hy_dir = tmp_path / "ext_data" / "ext_hy_ths"
    hy_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({
        "symbol": codes + weak_codes,
        "所属同花顺行业": ["半导体"] * 10 + ["银行"] * 6,
    }).write_parquet(hy_dir / "part.parquet")
    gn_dir = tmp_path / "ext_data" / "ext_gn_ths"
    gn_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({
        "symbol": codes + weak_codes,
        "所属概念": [
            "融资融券;国企改革;光刻机" + (";极小概念" if i < 3 else "")
            for i in range(10)
        ] + ["融资融券;高股息精选"] * 6,
    }).write_parquet(gn_dir / "part.parquet")

    enr = LocalEnricher(tmp_path)
    gn_map = enr.load_concept_map()
    assert gn_map[codes[0]] == ("光刻机",)
    assert weak_codes[0] not in gn_map  # 宽基标签已清洗

    # 2) 截尾均值 [-5%, +5%] 防止一只 +10% 一字板把板块均值拉偏
    rows = [
        normalize_row(_item(codes[0], auction_pct=10.0)),  # 截尾为 +5.0%
        *[normalize_row(_item(c, auction_pct=1.0)) for c in codes[1:]],
        *[normalize_row(_item(c, auction_pct=-1.0)) for c in weak_codes],
    ]
    erows, summary = enr.enrich_rows(rows, D0)
    by_code = {r["thscode"]: r for r in erows}
    # (5.0 + 9 * 1.0) / 10 = 1.40 (非截尾则是 1.90)
    assert by_code[codes[1]]["concept_open_avg"] == pytest.approx(1.4, abs=0.01)
    assert by_code[codes[1]]["ind_open_avg"] == pytest.approx(1.4, abs=0.01)
    assert summary["top_concepts"][0]["name"] == "光刻机"

    # 3) 双共振奖励与极低竞价额流动性惩罚
    high_liq = _enriched_item(
        "600001.SH", ind_rel_open=0.5, concept_rel_open=0.6, concept_mean_rel_open=0.4,
        auction_amount=5_000_000.0,
    )
    low_liq = {**high_liq, "auction_amount": 300_000.0}
    no_gn = {
        **high_liq, "top_concept": "", "concept_rel_open": None,
        "rel_concept_open": None, "concept_mean_rel_open": None,
    }
    assert compute_alpha_score(high_liq, []) > compute_alpha_score(low_liq, []) + 7.0
    assert compute_alpha_score(high_liq, []) > compute_alpha_score(no_gn, [])

    # 4) 截面统计包含双创 (创业板 30x + 科创板 688/689), 仅排除北交所 (.BJ) 与 ST
    star_c, gem_c, bj_c = "688001.SH", "300001.SZ", "920001.BJ"
    pl.DataFrame({
        "symbol": [*codes, star_c, gem_c, bj_c, *weak_codes],
        "所属同花顺行业": ["半导体"] * 13 + ["银行"] * 6,
    }).write_parquet(hy_dir / "part.parquet")
    enr2 = LocalEnricher(tmp_path)
    rows2 = [
        *[normalize_row(_item(c, auction_pct=1.0)) for c in codes],
        normalize_row(_item(star_c, auction_pct=5.0)),
        normalize_row(_item(gem_c, auction_pct=5.0)),
        normalize_row(_item(bj_c, auction_pct=-5.0)),  # 北交所不计入截面
        *[normalize_row(_item(c, auction_pct=0.0)) for c in weak_codes],
    ]
    erows2, summary2 = enr2.enrich_rows(rows2, D0)
    by_code2 = {r["thscode"]: r for r in erows2}
    # 半导体有效股 = 10只主板(1.0) + 1只科创(5.0) + 1只创业(5.0) = 12只, 不含北交(-5.0)
    assert summary2["total_stocks"] == 18
    expected_ind = (10 * 1.0 + 5.0 + 5.0) / 12
    assert by_code2[codes[0]]["ind_open_avg"] == pytest.approx(expected_ind, abs=0.01)


def test_phase1_phase2_v2_sector_heat_st_regex_and_taxonomy_archive(tmp_path):
    import polars as pl

    from backend.enrich import LocalEnricher

    # 1) ST 词边界正则不误删 BEST芯片/MSTAR, 但过滤 ST板块/*ST概念
    gn_dir = tmp_path / "ext_data" / "ext_gn_ths"
    hy_dir = tmp_path / "ext_data" / "ext_hy_ths"
    gn_dir.mkdir(parents=True, exist_ok=True)
    hy_dir.mkdir(parents=True, exist_ok=True)

    c_tide = [f"{600100 + i:06d}.SH" for i in range(10)]  # 10股半数涨停潮 (5只+10%, 5只0%)
    c_flat = [f"{600200 + i:06d}.SH" for i in range(8)]   # 8股整体高开+3%
    c_fake = [f"{600300 + i:06d}.SH" for i in range(10)]  # 10股单票公告假强 (1只+10%, 9只0%)
    all_codes = c_tide + c_flat + c_fake

    pl.DataFrame({
        "symbol": all_codes,
        "所属同花顺行业": ["行业A"] * 10 + ["行业B"] * 8 + ["行业C"] * 10,
    }).write_parquet(hy_dir / "part.parquet")
    pl.DataFrame({
        "symbol": all_codes,
        "所属概念": (
            ["BEST芯片;ST板块;*ST概念"] * 10
            + ["MSTAR概念"] * 8
            + ["单票伪概念"] * 10
        ),
    }).write_parquet(gn_dir / "part.parquet")

    enr = LocalEnricher(tmp_path)
    gn_map = enr.load_concept_map(D0, archive=True)
    assert gn_map[c_tide[0]] == ("BEST芯片",)
    assert gn_map[c_flat[0]] == ("MSTAR概念",)

    # 2) V2 综合热度排序: 半数涨停潮 > 整体高开+3% > 单票假强
    rows = (
        [normalize_row(_item(c, auction_pct=10.0)) for c in c_tide[:5]]
        + [normalize_row(_item(c, auction_pct=0.0)) for c in c_tide[5:]]
        + [normalize_row(_item(c, auction_pct=3.0)) for c in c_flat]
        + [normalize_row(_item(c_fake[0], auction_pct=10.0))]
        + [normalize_row(_item(c, auction_pct=0.0)) for c in c_fake[1:]]
    )
    erows, summary = enr.enrich_rows(rows, D0)
    by_code = {r["thscode"]: r for r in erows}

    # 偶数样本标准中位数: 28只股票中14只0.0、8只3.0、6只10.0 -> 索引13(0.0)与14(3.0)平均 = 1.50
    assert summary["med_pct"] == pytest.approx(1.5, abs=0.01)
    assert summary["strong_ratio"] is not None
    assert [c["name"] for c in summary["top_concepts"]] == ["BEST芯片", "MSTAR概念", "单票伪概念"]
    assert summary["top_concepts"][0]["raw_avg"] == pytest.approx(5.0, abs=0.01)
    assert summary["top_concepts"][0]["near_limit_n"] == 5
    assert by_code[c_tide[0]]["concept_near_limit_ratio"] == pytest.approx(50.0, abs=0.1)
    assert by_code[c_tide[0]]["concept_red_ratio"] == pytest.approx(50.0, abs=0.1)
    # 收缩系数 k=8.0: n=10, med_raw=5.0, mkt_med=1.5 -> med_adj=3.44, med_rel=1.94
    assert by_code[c_tide[0]]["concept_open_median"] == pytest.approx(3.44, abs=0.01)
    assert by_code[c_tide[0]]["ind_open_median"] == pytest.approx(3.44, abs=0.01)
    assert by_code[c_tide[0]]["concept_rel_median"] == pytest.approx(1.94, abs=0.01)
    assert by_code[c_tide[0]]["ind_rel_median"] == pytest.approx(1.94, abs=0.01)
    assert by_code[c_tide[5]]["rel_concept_median"] == pytest.approx(-3.44, abs=0.01)
    assert by_code[c_tide[5]]["rel_ind_median"] == pytest.approx(-3.44, abs=0.01)

    # 3) 次日 D1 源表变更并归档后, 回查历史日 D0 仍读取 D0 归档, 不发生归属漂移
    pl.DataFrame({
        "symbol": all_codes,
        "所属概念": ["新概念X"] * 10 + ["MSTAR概念"] * 8 + ["单票伪概念"] * 10,
    }).write_parquet(gn_dir / "part.parquet")
    gn_d1 = enr.load_concept_map(D1, archive=True)
    gn_d0_again = enr.load_concept_map(D0, archive=True)
    assert gn_d1[c_tide[0]] == ("新概念X",)
    assert gn_d0_again[c_tide[0]] == ("BEST芯片",)


def test_dragon_fields_live_and_backtest_alignment_plus_sz_fallback(tmp_path):
    """验证 5 个新增龙头/情绪字段实盘与回测对齐, 及深市缺 instruments 时的兜底。"""
    import polars as pl

    from backend.enrich import LocalEnricher

    sh_code = "600001.SH"
    sz_gem = "300001.SZ"
    sz_st = "000099.SZ"
    codes = [sh_code, sz_gem, sz_st]

    hy_dir = tmp_path / "ext_data" / "ext_hy_ths"
    hy_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({
        "symbol": codes,
        "股票简称": ["沪市龙头", "创业龙头", "*ST深市风险"],
        "所属同花顺行业": ["半导体", "半导体", "半导体"],
    }).write_parquet(hy_dir / "part.parquet")

    # 故意只在 instruments.parquet 中写沪市 600001.SH, 复现本地缺失深市名称与流通股本场景
    inst_dir = tmp_path / "instruments"
    inst_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({
        "symbol": [sh_code], "name": ["沪市龙头"], "float_shares": [5e8],
    }).write_parquet(inst_dir / "instruments.parquet")

    # 构造 35 天历史日K: 第 29 天让 300001.SZ 20cm 封板
    # (consecutive_limit_ups 置 None 以验证 OHLC 自算)
    start = date(2026, 9, 1)
    for step in range(35):
        d = start + timedelta(days=step)
        folder = tmp_path / "kline_daily_enriched" / f"date={d.isoformat()}"
        folder.mkdir(parents=True, exist_ok=True)
        # 沪市平稳缓涨; 创业龙头前 25 天 10.0, 第 25~28 天逐步走强, 第 29 天(9/30) 20% 封板
        c_sh = 10.0 + step * 0.05
        if step < 25:
            c_gem, h_gem = 10.0, 10.2
        elif step < 29:
            c_gem, h_gem = 10.0 + (step - 24) * 0.25, 10.0 + (step - 24) * 0.25 + 0.1
        elif step == 29:
            c_gem, h_gem = 13.2, 13.2  # 较前一日 11.0 涨幅 +20% 封板
        else:
            c_gem, h_gem = 13.2 + (step - 29) * 0.1, 13.2 + (step - 29) * 0.1 + 0.2
        pl.DataFrame({
            "symbol": codes,
            "date": [d] * 3,
            "open": [c_sh, 13.2 * 1.02 if step == 30 else c_gem, 5.0],
            "high": [c_sh + 0.1, h_gem, 5.1],
            "low": [c_sh - 0.1, c_gem * 0.99, 4.9],
            "close": [c_sh, c_gem, 5.0],
            "volume": [100_000.0] * 3,
            "amount": [300_000_000.0, 300_000_000.0, 100_000_000.0],
            "turnover_rate": [5.0, 5.0, 2.0],  # 3亿 / 5% = 60亿流通市值
            "consecutive_limit_ups": [0, None, 0],
        }).write_parquet(folder / "part.parquet")

    enr = LocalEnricher(tmp_path)

    # 1) 实盘第 30 天 (封板次日): 验证 5 个新增龙头/情绪字段
    day30 = start + timedelta(days=30)
    rows_live = [
        normalize_row(_item(sh_code, name="沪市龙头", auction_pct=-1.0)),
        normalize_row(_item(sz_gem, name="创业龙头", auction_pct=3.5)),
        normalize_row(_item(sz_st, name="*ST深市风险", auction_pct=4.0)),
    ]
    erows, summary = enr.enrich_rows(rows_live, day30)
    by_code = {r["thscode"]: r for r in erows}
    # 有效正常股仅 sh_code(-1.0) 与 sz_gem(+3.5), 剔除 ST -> 红盘率 = 50.0%
    assert summary["red_ratio"] == pytest.approx(50.0, abs=0.1)
    assert by_code[sz_gem]["mkt_red_ratio"] == pytest.approx(50.0, abs=0.1)
    # 昨日封板股仅 sz_gem (OHLC 自算 20cm 封板, 无视 consecutive_limit_ups=None) -> 今溢价 = +3.50%
    assert summary["prev_lu_open_prem"] == pytest.approx(3.5, abs=0.01)
    assert by_code[sz_gem]["prev_lu_open_prem"] == pytest.approx(3.5, abs=0.01)
    assert by_code[sz_gem]["touch_lu_10d"] == 1.0
    assert by_code[sz_gem]["ret_10d"] == pytest.approx(32.0, abs=0.1)
    assert by_code[sz_gem]["ma5_ma20_spread"] > 0

    # 2) 回测面板: 深市 sz_gem 兜底流通市值 60亿、sz_st 兜底名称去 ST, 5 个新字段齐全
    panel = enr._load_backtest_panel()
    d30_gem = panel.filter((pl.col("thscode") == sz_gem) & (pl.col("date") == day30)).to_dicts()[0]
    d30_st = panel.filter((pl.col("thscode") == sz_st) & (pl.col("date") == day30)).to_dicts()[0]
    assert d30_st["name"] == "*ST深市风险"
    assert d30_gem["name"] == "创业龙头"
    assert d30_gem["float_market_cap"] == pytest.approx(6_000_000_000.0, rel=1e-3)
    assert d30_gem["touch_lu_10d"] == 1.0
    assert d30_gem["ret_10d"] == pytest.approx(32.0, abs=0.1)
    assert d30_gem["ma5_ma20_spread"] > 0
    assert d30_gem["prev_lu_open_prem"] == pytest.approx(2.0, abs=0.01)

    # 回测带 exclude_st + float_cap >= 20亿 能命中深市创业龙头, 同时不命中深市 *ST
    bt = enr.backtest_strategy({
        "id": "u_sz_check", "name": "深市兜底校验",
        "base": {
            "exclude_st": True, "valid_trade": True, "exclude_star_bj": False,
            "float_cap": {"enabled": True, "min": 2_000_000_000.0, "max": None},
        },
        "conditions": [
            {"field": "touch_lu_10d", "op": "gte", "value": 1.0},
            {"field": "ret_10d", "op": "gte", "value": 10.0},
            {"field": "ma5_ma20_spread", "op": "gt", "value": 0.0},
        ],
        "sort": {"field": "ret_10d", "desc": True}, "limit": 5,
    })
    assert bt["skipped_fields"] == []
    assert bt["d232"]["picks"] >= 1


def test_official_picks_refresh_signals_and_drop_retired_tags(client):
    svc = client.svc
    svc.scanner.run(trigger="manual")

    # 1) 有快照的正式出票记录若残留旧版下线标签 (强阳洗盘/主线共振), 应被当天增强快照的新信号覆盖
    rec = svc.store.read_picks(D0)
    assert rec is not None and rec["items"]
    for it in rec["items"]:
        it["signals"] = [
            {"label": "强阳洗盘", "kind": "opp", "tone": "mint"},
            {"label": "主线共振", "kind": "opp", "tone": "mint"},
        ]
        it["signal_tags"] = "强阳洗盘,主线共振"
    svc.store.write_picks(D0, rec)

    r = client.get(f"{P}/picks", params={"date": D0.isoformat()}).json()
    assert r["official"] is True
    for it in r["items"]:
        labels = [s["label"] for s in it["signals"]]
        assert "强阳洗盘" not in labels and "主线共振" not in labels
        assert "强阳洗盘" not in it["signal_tags"] and "主线共振" not in it["signal_tags"]

    # 2) 无快照兜底时, 也应过滤已下线标签、保留现行有效标签
    orphan_day = date(2026, 4, 10)
    svc.store.write_picks(orphan_day, {
        "date": orphan_day.isoformat(),
        "picked_at": _cn(orphan_day, 9, 25).isoformat(),
        "trigger": "manual",
        "strategy": preset_by_id("preset_sector_dip"),
        "items": [{
            **_enriched_item("600001.SH"),
            "rank": 1,
            "signals": [
                {"label": "强阳洗盘", "kind": "opp", "tone": "mint"},
                {"label": "强势补涨", "kind": "opp", "tone": "teal"},
            ],
            "signal_tags": "强阳洗盘,强势补涨",
        }],
        "universe": 1, "rows": 1, "partial": False,
    })
    r_orphan = client.get(f"{P}/picks", params={"date": orphan_day.isoformat()}).json()
    assert r_orphan["official"] is True
    assert [s["label"] for s in r_orphan["items"][0]["signals"]] == ["强势补涨"]
    assert r_orphan["items"][0]["signal_tags"] == "强势补涨"



