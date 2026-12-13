"""竞价快照字段元数据 (fuyao 竞价快照 + 9:20 演变 + 本地历史/行业增强字段)。

数值口径与接口原样一致, 不做单位换算 (2026-12-03 实测样本核对):
- ``*_pct`` 为百分数 (0.35 = 0.35%), 与策略表阈值同口径;
  竞价涨幅 = 竞价价/昨收-1; 竞价换手 = 竞价量(股)/流通股本; 竞价昨比 = 竞价量/昨日全天成交量;
- 竞价量 / 未匹配量单位为手 (竞价量 × 100 × 竞价价 = 竞价额);
- 金额 / 市值单位为元; 流通市值按最新价计算, 盘中会变;
- 增强字段由 TSP 本地 ``kline_daily_enriched``、``ext_data/ext_hy_ths`` 与 ``ext_data/ext_gn_ths``
  零网络计算, 缺失对应本地数据时平滑置 None, 不阻断扫描与筛选。
"""
from __future__ import annotations

import math
from typing import Any

# (name, dtype, label, unit)
SNAPSHOT_FIELDS: tuple[tuple[str, str, str, str], ...] = (
    ("thscode", "string", "代码", ""),
    ("ticker", "string", "证券代码", ""),
    ("name", "string", "名称", ""),
    ("auction_price", "float", "竞价价", "元"),
    ("auction_pct", "float", "竞价涨幅", "%"),
    ("auction_volume", "float", "竞价量", "手"),
    ("auction_amount", "float", "竞价额", "元"),
    ("auction_unmatched", "float", "未匹配量", "手"),
    ("auction_turnover_pct", "float", "竞价换手", "%"),
    ("auction_yesterday_ratio_pct", "float", "竞价昨比", "%"),
    ("auction_volume_ratio", "float", "接口量比", ""),
    ("pre_close_price", "float", "昨收", "元"),
    ("open_price", "float", "开盘价", "元"),
    ("last_price", "float", "最新价", "元"),
    ("float_market_cap", "float", "流通市值", "元"),
)

# 派生字段: 未匹配金额 = 未匹配量(手) × 100 × 竞价价 (元)
DERIVED_FIELDS: tuple[tuple[str, str, str, str], ...] = (
    ("unmatched_amount", "float", "未匹配金额", "元"),
)

# 9:20:10 不可撤单基线与 9:20→9:25 演变字段 (写入快照 parquet, 缺失时为 None)
BASELINE_FIELDS: tuple[tuple[str, str, str, str], ...] = (
    ("auction_pct_920", "float", "9:20竞价涨幅", "%"),
    ("auction_amount_920", "float", "9:20竞价额", "元"),
    ("auction_delta_pct", "float", "9:20→9:25演变", "%"),
    ("auction_amt_mult", "float", "尾盘放量倍数", "倍"),
)

# 本地历史日K + 同花顺行业/概念 9:25 截面增强字段 (实时计算, 支持策略筛选与排序)
ENRICHED_FIELDS: tuple[tuple[str, str, str, str], ...] = (
    ("mkt_red_ratio", "float", "大盘红盘率", "%"),
    ("prev_lu_open_prem", "float", "昨涨停今溢价", "%"),
    ("industry", "string", "所属行业", ""),
    ("ind_open_avg", "float", "行业竞价均值", "%"),
    ("ind_open_median", "float", "行业收缩中位", "%"),
    ("ind_rel_open", "float", "行业相对大盘", "%"),
    ("rel_ind_open", "float", "相对行业折溢价", "%"),
    ("ind_rel_median", "float", "行业中位强弱", "%"),
    ("rel_ind_median", "float", "相对行业中位", "%"),
    ("ind_strong_n", "float", "行业强势家数", "只"),
    ("ind_red_ratio", "float", "行业红盘率", "%"),
    ("ind_strong_ratio", "float", "行业强势率", "%"),
    ("ind_near_limit_ratio", "float", "行业涨停共振", "%"),
    ("top_concept", "string", "领涨概念", ""),
    ("concept_open_avg", "float", "概念竞价均值", "%"),
    ("concept_open_median", "float", "概念收缩中位", "%"),
    ("concept_rel_open", "float", "概念相对大盘", "%"),
    ("rel_concept_open", "float", "相对概念折溢价", "%"),
    ("concept_rel_median", "float", "概念中位强弱", "%"),
    ("rel_concept_median", "float", "相对概念中位", "%"),
    ("concept_mean_rel_open", "float", "概念综合强弱", "%"),
    ("concept_strong_n", "float", "概念强势家数", "只"),
    ("concept_red_ratio", "float", "概念红盘率", "%"),
    ("concept_strong_ratio", "float", "概念强势率", "%"),
    ("concept_near_limit_ratio", "float", "概念涨停共振", "%"),
    ("prev_pct", "float", "昨日涨幅", "%"),
    ("ret_3d", "float", "近3日涨幅", "%"),
    ("ret_5d", "float", "近5日涨幅", "%"),
    ("ret_10d", "float", "近10日涨幅", "%"),
    ("ret_20d", "float", "近20日涨幅", "%"),
    ("ma20_bias", "float", "MA20偏离", "%"),
    ("ma5_ma20_spread", "float", "MA5/MA20强弱", "%"),
    ("prev_turnover", "float", "昨日换手", "%"),
    ("prev_amp", "float", "昨日振幅", "%"),
    ("prev_close_pos", "float", "昨收盘位置", ""),
    ("prev_amount", "float", "昨日成交额", "元"),
    ("prev_limit_ups", "float", "昨连板数", "板"),
    ("prev2_limit_ups", "float", "前日连板数", "板"),
    ("touch_lu_10d", "float", "近10日触板次", "次"),
    ("lu_20d", "float", "近20日涨停次", "次"),
    ("calc_vol_ratio", "float", "竞价量比", "倍"),
    ("alpha_score", "float", "综合评分", "分"),
    ("signal_tags", "string", "信号标签", ""),
)

SNAPSHOT_STORAGE_FIELDS = SNAPSHOT_FIELDS + DERIVED_FIELDS + BASELINE_FIELDS
ALL_FIELDS = SNAPSHOT_STORAGE_FIELDS + ENRICHED_FIELDS
FIELD_TYPES: dict[str, str] = {name: dtype for name, dtype, _, _ in ALL_FIELDS}
FLOAT_FIELDS = tuple(name for name, dtype, _, _ in ALL_FIELDS if dtype == "float")
STRING_FIELDS = tuple(name for name, dtype, _, _ in ALL_FIELDS if dtype == "string")


# 策略编辑时金额按万元输入, 减少输入的零; 存储与计算仍用接口原值 (元)。
# 价格类字段 (元/股) 不缩放。
INPUT_SCALES: dict[str, tuple[str, float]] = {
    "auction_amount": ("万元", 10_000.0),
    "auction_amount_920": ("万元", 10_000.0),
    "float_market_cap": ("万元", 10_000.0),
    "unmatched_amount": ("万元", 10_000.0),
    "prev_amount": ("万元", 10_000.0),
}


def field_meta() -> list[dict[str, Any]]:
    out = []
    for n, d, label, u in ALL_FIELDS:
        input_unit, input_scale = INPUT_SCALES.get(n, (u, 1.0))
        out.append({"name": n, "dtype": d, "label": label, "unit": u,
                    "input_unit": input_unit, "input_scale": input_scale})
    return out


def to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def normalize_row(item: Any) -> dict[str, Any] | None:
    """接口行 → 规范行。缺 thscode 的行丢弃; 数值字段非有限值记 None, 不伪造。"""
    if not isinstance(item, dict):
        return None
    thscode = str(item.get("thscode") or "").strip().upper()
    if not thscode:
        return None
    row: dict[str, Any] = {"thscode": thscode}
    ticker = str(item.get("ticker") or "").strip() or thscode.split(".", 1)[0]
    row["ticker"] = ticker
    row["name"] = str(item.get("name") or "").strip()
    for name, dtype, _, _ in SNAPSHOT_FIELDS:
        if dtype == "float":
            row[name] = to_float(item.get(name))
    unmatched, price = row.get("auction_unmatched"), row.get("auction_price")
    row["unmatched_amount"] = (
        unmatched * 100.0 * price if unmatched is not None and price is not None else None
    )
    for name, _, _, _ in BASELINE_FIELDS:
        row[name] = to_float(item.get(name))
    return row
