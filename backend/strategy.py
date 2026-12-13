"""竞价选股策略: 结构化条件 (字段 + 运算符 + 值, 多条 AND), 不执行任意表达式。

策略结构::

    {
      "id": "preset_standard", "name": "标准强势异动", "description": "...",
      "preset": true,
      "base": {"exclude_st": true, "valid_trade": true,
               "float_cap": {"enabled": true, "min": 2e9, "max": 2e10},
               "exclude_star_bj": true},
      "conditions": [{"field": "auction_pct", "op": "between", "value": 2, "value2": 7.5}],
      "sort": {"field": "auction_yesterday_ratio_pct", "desc": true},
      "limit": null
    }

``compile_strategy`` 把策略编译为逐行谓词, 扫描时可对每个返回批次直接过滤
(边取边筛), 全部返回后只对命中行排序。
"""
from __future__ import annotations

import copy
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from .fields import FIELD_TYPES, to_float

NUMERIC_OPS = ("gt", "gte", "lt", "lte", "eq", "ne", "between")
STRING_OPS = (
    "eq", "ne", "contains", "contains_any", "not_contains", "startswith", "not_startswith",
)
OP_LABELS = {
    "gt": ">", "gte": "≥", "lt": "<", "lte": "≤", "eq": "=", "ne": "≠",
    "between": "介于", "contains": "包含", "contains_any": "包含任一", "not_contains": "不包含",
    "startswith": "开头是", "not_startswith": "开头不是",
}
MAX_CONDITIONS = 40
MAX_NAME_LEN = 40
MAX_DESC_LEN = 300
MAX_STR_VALUE_LEN = 40
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

DEFAULT_STRATEGY_ID = "preset_sector_dip"
LEGACY_PRESET_IDS = frozenset({"preset_standard", "preset_relay", "preset_dip"})

_DEFAULT_BASE: dict[str, Any] = {
    "exclude_st": True,
    "valid_trade": True,
    "float_cap": {"enabled": True, "min": 3_000_000_000.0, "max": 60_000_000_000.0},
    "exclude_star_bj": True,
}


def _base_with_cap(min_cap: float, max_cap: float) -> dict[str, Any]:
    return {
        "exclude_st": True,
        "valid_trade": True,
        "float_cap": {"enabled": True, "min": min_cap, "max": max_cap},
        "exclude_star_bj": True,
    }


def _cond(field: str, op: str, value: Any, value2: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {"field": field, "op": op, "value": value}
    if value2 is not None:
        out["value2"] = value2
    return out


PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "preset_sector_dip",
        "name": "行业+概念双共振低吸",
        "description": (
            "默认推荐。行业与细分概念双双跑赢大盘 + 个股相对板块折价未抢跑 + 昨低换手低振幅，"
            "232日样本内外总盈亏与次日冲高胜率双优。"
        ),
        "preset": True,
        "base": copy.deepcopy(_DEFAULT_BASE),
        "conditions": [
            _cond("ind_rel_open", "gte", 0.2),
            _cond("concept_rel_open", "gte", 0.2),
            _cond("rel_ind_open", "lte", -0.8),
            _cond("auction_pct", "between", -3.5, 0.5),
            _cond("prev_turnover", "lte", 6.0),
            _cond("prev_amp", "lte", 6.0),
            _cond("ret_3d", "gte", -3.0),
            _cond("prev_amount", "gte", 100_000_000.0),
        ],
        "sort": {"field": "rel_concept_open", "desc": False},
        "limit": 8,
    },
    {
        "id": "preset_v2_median_dip",
        "name": "中位主线广度精选",
        "description": (
            "V2多维精选低吸。行业与概念收缩中位数(k=8)双跑赢大盘 + 领涨概念过半红盘验证广度"
            " + 个股相对行业中位折价，低频高胜率（232日总盈亏+1.27%、次日冲高>1%达70.8%）。"
        ),
        "preset": True,
        "base": copy.deepcopy(_DEFAULT_BASE),
        "conditions": [
            _cond("ind_rel_median", "gte", 0.15),
            _cond("concept_rel_median", "gte", 0.15),
            _cond("concept_red_ratio", "gte", 50.0),
            _cond("rel_ind_median", "lte", -0.8),
            _cond("auction_pct", "between", -3.5, 0.5),
            _cond("prev_turnover", "lte", 6.0),
            _cond("prev_amp", "lte", 6.0),
            _cond("ret_3d", "gte", -3.0),
            _cond("prev_amount", "gte", 100_000_000.0),
        ],
        "sort": {"field": "rel_concept_median", "desc": False},
        "limit": 8,
    },
    {
        "id": "preset_dragon_dip",
        "name": "主线真龙多头低吸",
        "description": (
            "多头龙头分歧低吸。近20日有涨停基因且昨非涨停 + 处于MA20上方多头区间"
            " + 行业与概念V2中位双强过半红盘 + 个股相对折价未抢跑，"
            "全市场232日四季全正、次日冲高>1%达71.9%。"
        ),
        "preset": True,
        "base": copy.deepcopy(_DEFAULT_BASE),
        "conditions": [
            _cond("lu_20d", "gte", 1.0),
            _cond("prev_limit_ups", "eq", 0.0),
            _cond("ma20_bias", "between", 0.0, 20.0),
            _cond("ind_rel_median", "gte", 0.15),
            _cond("concept_rel_median", "gte", 0.15),
            _cond("concept_red_ratio", "gte", 50.0),
            _cond("rel_ind_median", "lte", -0.6),
            _cond("auction_pct", "between", -3.5, 0.5),
            _cond("prev_turnover", "lte", 8.0),
            _cond("prev_amp", "lte", 7.0),
            _cond("ret_3d", "gte", -3.0),
            _cond("prev_amount", "gte", 150_000_000.0),
        ],
        "sort": {"field": "rel_concept_median", "desc": False},
        "limit": 6,
    },
    {
        "id": "preset_zt_pullback",
        "name": "涨停基因分歧承接",
        "description": (
            "活跃股低吸。近20日有涨停基因 + 昨非涨停消化浮筹 + 今日相对行业折价微低开，"
            "按相对概念折价由深到浅排序，样本内外超额与次日冲高表现更稳。"
        ),
        "preset": True,
        "base": copy.deepcopy(_DEFAULT_BASE),
        "conditions": [
            _cond("lu_20d", "gte", 1.0),
            _cond("prev_limit_ups", "eq", 0.0),
            _cond("rel_ind_open", "lte", -0.5),
            _cond("auction_pct", "between", -3.5, 0.0),
            _cond("prev_turnover", "lte", 8.0),
            _cond("prev_amp", "lte", 7.0),
            _cond("prev_amount", "gte", 100_000_000.0),
        ],
        "sort": {"field": "rel_concept_open", "desc": False},
        "limit": 8,
    },
    {
        "id": "preset_yang_wash",
        "name": "强阳洗盘承接",
        "description": (
            "趋势吸筹洗盘。昨日饱满中阳(2.5%~7.5%，无长上影) + 行业不弱 + 今早微低开洗浮筹。"
        ),
        "preset": True,
        "base": copy.deepcopy(_DEFAULT_BASE),
        "conditions": [
            _cond("prev_pct", "between", 2.5, 7.5),
            _cond("prev_close_pos", "gte", 0.65),
            _cond("prev_turnover", "lte", 8.0),
            _cond("ind_rel_open", "gte", 0.0),
            _cond("auction_pct", "between", -3.0, 0.0),
            _cond("prev_amount", "gte", 100_000_000.0),
        ],
        "sort": {"field": "alpha_score", "desc": True},
        "limit": 8,
    },
    {
        "id": "preset_dragon_surge",
        "name": "超强龙头·顺风加速",
        "description": (
            "情绪门控右侧龙头（主板+创业板）。仅在9:25大盘红盘率≥55%且昨涨停今溢价≥1%的偏暖日出手，"
            "锁定近10日触板主升多头活龙与强势概念共振，震荡退潮期自动空仓避险。"
        ),
        "preset": True,
        "base": {
            "exclude_st": True,
            "valid_trade": True,
            "float_cap": {"enabled": True, "min": 2_000_000_000.0, "max": None},
            "exclude_star_bj": False,
        },
        "conditions": [
            _cond("mkt_red_ratio", "gte", 55.0),
            _cond("prev_lu_open_prem", "gte", 1.0),
            _cond("touch_lu_10d", "gte", 1.0),
            _cond("ret_10d", "between", 10.0, 40.0),
            _cond("ma5_ma20_spread", "gt", 0.0),
            _cond("concept_rel_median", "gte", 0.25),
            _cond("concept_red_ratio", "gte", 60.0),
            _cond("auction_pct", "between", 0.5, 4.5),
            _cond("prev_amount", "gte", 200_000_000.0),
            _cond("ticker", "not_startswith", "688"),
            _cond("ticker", "not_startswith", "689"),
            _cond("thscode", "not_contains", ".BJ"),
        ],
        "sort": {"field": "alpha_score", "desc": True},
        "limit": 5,
    },
    {
        "id": "preset_relay_turn",
        "name": "首板弱转强 / 断板反包",
        "description": (
            "短线接力专项池。捕捉昨日首板弱转强、连板加速及前日涨停断板反包，"
            "自动剔除竞价强转弱砸盘。"
        ),
        "preset": True,
        "base": _base_with_cap(2_000_000_000.0, 40_000_000_000.0),
        "conditions": [
            _cond("signal_tags", "contains_any", "首板弱转强,断板反包,连板加速"),
            _cond("signal_tags", "not_contains", "竞价强转弱"),
            _cond("ret_20d", "lt", 35.0),
            _cond("prev_amount", "gte", 80_000_000.0),
        ],
        "sort": {"field": "alpha_score", "desc": True},
        "limit": 10,
    },
    {
        "id": "preset_mainline_surge",
        "name": "主线概念强势抢筹",
        "description": (
            "盘前右侧观察池。细分概念高开共振 + 竞价放量且有买盘未匹配，"
            "建议结合分时与题材龙头二次精选。"
        ),
        "preset": True,
        "base": _base_with_cap(2_000_000_000.0, 35_000_000_000.0),
        "conditions": [
            _cond("concept_rel_open", "gte", 0.3),
            _cond("concept_strong_n", "gte", 2.0),
            _cond("auction_pct", "between", 1.0, 5.5),
            _cond("auction_amount", "gte", 5_000_000.0),
            _cond("auction_yesterday_ratio_pct", "between", 0.8, 12.0),
            _cond("auction_unmatched", "gt", 0.0),
            _cond("ret_20d", "lt", 30.0),
        ],
        "sort": {"field": "alpha_score", "desc": True},
        "limit": 10,
    },
)
PRESET_IDS = frozenset(p["id"] for p in PRESETS)


def preset_by_id(strategy_id: str) -> dict[str, Any] | None:
    for p in PRESETS:
        if p["id"] == strategy_id:
            return copy.deepcopy(p)
    return None


def default_strategies() -> list[dict[str, Any]]:
    return [copy.deepcopy(p) for p in PRESETS]


# ---------------------------------------------------------------- 校验

def _num(value: Any, label: str) -> float:
    num = to_float(value)
    if num is None:
        raise ValueError(f"{label} 需要有效数字")
    return num


def _validate_condition(raw: Any, idx: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"第 {idx} 条条件格式无效")
    field = raw.get("field")
    op = raw.get("op")
    dtype = FIELD_TYPES.get(field) if isinstance(field, str) else None
    if dtype is None:
        raise ValueError(f"第 {idx} 条条件字段无效: {field!r}")
    label = f"第 {idx} 条条件"
    if dtype == "float":
        if op not in NUMERIC_OPS:
            raise ValueError(f"{label}: 数值字段不支持运算符 {op!r}")
        out: dict[str, Any] = {"field": field, "op": op, "value": _num(raw.get("value"), label)}
        if op == "between":
            hi = _num(raw.get("value2"), label)
            lo = out["value"]
            if hi < lo:
                raise ValueError(f"{label}: 区间上限不能小于下限")
            out["value2"] = hi
        return out
    if op not in STRING_OPS:
        raise ValueError(f"{label}: 文本字段不支持运算符 {op!r}")
    value = raw.get("value")
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_STR_VALUE_LEN:
        raise ValueError(f"{label}: 文本值需为 1~{MAX_STR_VALUE_LEN} 个字符")
    return {"field": field, "op": op, "value": value.strip()}


def _validate_base(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    cap_raw = raw.get("float_cap") if isinstance(raw.get("float_cap"), dict) else {}
    cap_enabled = bool(cap_raw.get("enabled", False))
    cap_min = to_float(cap_raw.get("min"))
    cap_max = to_float(cap_raw.get("max"))
    if cap_enabled:
        if cap_min is None and cap_max is None:
            raise ValueError("流通市值区间至少填写一端")
        if cap_min is not None and cap_max is not None and cap_max < cap_min:
            raise ValueError("流通市值上限不能小于下限")
    return {
        "exclude_st": bool(raw.get("exclude_st", False)),
        "valid_trade": bool(raw.get("valid_trade", False)),
        "float_cap": {"enabled": cap_enabled, "min": cap_min, "max": cap_max},
        "exclude_star_bj": bool(raw.get("exclude_star_bj", False)),
    }


def validate_strategy(raw: Any, *, strategy_id: str | None = None) -> dict[str, Any]:
    """校验并规范化策略; 非法输入抛 ValueError (文案可直接展示)。"""
    if not isinstance(raw, dict):
        raise ValueError("策略格式无效")
    sid = strategy_id if strategy_id is not None else raw.get("id")
    if not isinstance(sid, str) or not _ID_RE.fullmatch(sid):
        raise ValueError("策略 ID 只能包含小写字母、数字、下划线和连字符")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > MAX_NAME_LEN:
        raise ValueError(f"策略名称需为 1~{MAX_NAME_LEN} 个字符")
    desc = raw.get("description") or ""
    if not isinstance(desc, str) or len(desc) > MAX_DESC_LEN:
        raise ValueError(f"策略说明不能超过 {MAX_DESC_LEN} 个字符")
    conds_raw = raw.get("conditions") or []
    if not isinstance(conds_raw, list) or len(conds_raw) > MAX_CONDITIONS:
        raise ValueError(f"条件最多 {MAX_CONDITIONS} 条")
    conditions = [_validate_condition(c, i + 1) for i, c in enumerate(conds_raw)]
    sort_raw = raw.get("sort") if isinstance(raw.get("sort"), dict) else {}
    sort_field = sort_raw.get("field") or "auction_pct"
    if FIELD_TYPES.get(sort_field) != "float":
        raise ValueError(f"排序字段无效: {sort_field!r}")
    limit = raw.get("limit")
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500
    ):
        raise ValueError("最多出票数需为 1~500 的整数, 或留空不限")
    return {
        "id": sid,
        "name": name.strip(),
        "description": desc.strip(),
        "preset": sid in PRESET_IDS,
        "base": _validate_base(raw.get("base")),
        "conditions": conditions,
        "sort": {"field": sort_field, "desc": bool(sort_raw.get("desc", True))},
        "limit": limit,
    }


# ---------------------------------------------------------------- 执行

Predicate = Callable[[dict[str, Any]], bool]


def _numeric_pred(field: str, op: str, v: float, v2: float | None) -> Predicate:
    def pred(row: dict[str, Any]) -> bool:
        x = row.get(field)
        if x is None:
            return False
        if op == "gt":
            return x > v
        if op == "gte":
            return x >= v
        if op == "lt":
            return x < v
        if op == "lte":
            return x <= v
        if op == "eq":
            return x == v
        if op == "ne":
            return x != v
        return v <= x <= v2  # between, 闭区间
    return pred


def _string_pred(field: str, op: str, v: str) -> Predicate:
    tokens = [t.strip() for t in re.split(r"[,，|]", v) if t.strip()]

    def pred(row: dict[str, Any]) -> bool:
        x = row.get(field)
        if not isinstance(x, str):
            return False
        if op == "eq":
            return x == v
        if op == "ne":
            return x != v
        if op == "contains":
            return v in x
        if op == "contains_any":
            return any(t in x for t in tokens)
        if op == "not_contains":
            return v not in x
        if op == "startswith":
            return x.startswith(v)
        return not x.startswith(v)
    return pred


def _is_star_or_bj(row: dict[str, Any]) -> bool:
    """双创板 (创业板 30x、科创板 688/689) 与北交所 (.BJ 或 4/8/92 开头)。"""
    ticker = str(row.get("ticker") or "")
    thscode = str(row.get("thscode") or "")
    return (
        ticker.startswith(("30", "688", "689", "4", "8", "92"))
        or thscode.endswith(".BJ")
    )


def _base_preds(base: dict[str, Any]) -> list[Predicate]:
    preds: list[Predicate] = []
    if base.get("exclude_st"):
        preds.append(lambda r: "ST" not in str(r.get("name") or "").upper())
    if base.get("valid_trade"):
        preds.append(
            lambda r: (r.get("auction_price") or 0) > 0 and (r.get("auction_volume") or 0) > 0
        )
    cap = base.get("float_cap") or {}
    if cap.get("enabled"):
        lo, hi = cap.get("min"), cap.get("max")

        def cap_pred(r: dict[str, Any]) -> bool:
            x = r.get("float_market_cap")
            if x is None:
                return False
            return (lo is None or x >= lo) and (hi is None or x <= hi)
        preds.append(cap_pred)
    if base.get("exclude_star_bj"):
        preds.append(lambda r: not _is_star_or_bj(r))
    return preds


@dataclass(frozen=True)
class CompiledStrategy:
    strategy: dict[str, Any]
    predicates: tuple[Predicate, ...]

    def match(self, row: dict[str, Any]) -> bool:
        return all(p(row) for p in self.predicates)

    def filter(self, rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        return [r for r in rows if self.match(r)]

    def rank(self, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """按排序字段排序 (缺值置底, 同值按代码), 截断到 limit, 附名次。"""
        field = self.strategy["sort"]["field"]
        desc = self.strategy["sort"]["desc"]
        present = [r for r in hits if r.get(field) is not None]
        missing = [r for r in hits if r.get(field) is None]
        present.sort(key=lambda r: r["thscode"])
        present.sort(key=lambda r: r[field], reverse=desc)
        missing.sort(key=lambda r: r["thscode"])
        ordered = present + missing
        limit = self.strategy.get("limit")
        if limit:
            ordered = ordered[:limit]
        return [{**r, "rank": i + 1} for i, r in enumerate(ordered)]

    def run(self, rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        return self.rank(self.filter(rows))


def compile_strategy(strategy: dict[str, Any]) -> CompiledStrategy:
    s = validate_strategy(strategy)
    preds = _base_preds(s["base"])
    for c in s["conditions"]:
        if FIELD_TYPES[c["field"]] == "float":
            preds.append(_numeric_pred(c["field"], c["op"], c["value"], c.get("value2")))
        else:
            preds.append(_string_pred(c["field"], c["op"], c["value"]))
    return CompiledStrategy(s, tuple(preds))
