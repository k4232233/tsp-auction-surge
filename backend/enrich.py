"""TSP 本地日K/行业/概念双轨增强、12项盘前信号打标、市场环境汇总与近1年历史回测。

零额外网络请求: 直接读取 TSP 数据目录下的:
- ``kline_daily_enriched/date=YYYY-MM-DD/*.parquet`` (历史形态/换手/连板/5日均量)
- ``ext_data/ext_hy_ths/part.parquet`` (同花顺全市场行业分类)
- ``ext_data/ext_gn_ths/part.parquet`` (同花顺细分题材概念, 自动清洗宽基/大杂烩标签)
- ``instruments/instruments.parquet`` (回测时过滤 ST 及估算流通市值)

任何本地数据集缺失时优雅降级 (对应字段为 None, 不报错、不阻断 9:25 扫描)。
"""
from __future__ import annotations

import logging
import math
import os
import re
import threading
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from .fields import ENRICHED_FIELDS, to_float
from .strategy import validate_strategy

logger = logging.getLogger(__name__)

_DATE_DIR_RE = re.compile(r"^date=(\d{4}-\d{2}-\d{2})$")
_HISTORY_LOOKBACK_DAYS = 25
_CLIP_BOUND = 5.0
_CONCEPT_MIN_SIZE = 8
_CONCEPT_MAX_SIZE = 150
_CONCEPT_MIN_ACTIVE = 5
_CONCEPT_NOISE_KW: tuple[str, ...] = (
    "融券", "股通", "MSCI", "标普", "富时", "同花顺", "ST", "百元", "高股息",
    "证金", "汇金", "社保", "QFII", "中字头", "央企", "国企改革", "专精特新",
    "小盘", "大盘", "微盘", "昨日", "连板", "涨停", "新股", "次新", "重组", "股权转让",
)

# 支持在日K历史回测中评估的字段 (纯盘口字段如 auction_amount/unmatched/9:20演变 无法由日K还原)
BACKTEST_SUPPORTED_FIELDS = frozenset({
    "thscode", "ticker", "name",
    "auction_price", "auction_pct", "pre_close_price", "open_price", "float_market_cap",
    "industry", "ind_open_avg", "ind_rel_open", "rel_ind_open", "ind_strong_n",
    "top_concept", "concept_open_avg", "concept_rel_open", "rel_concept_open",
    "concept_mean_rel_open", "concept_strong_n",
    "prev_pct", "ret_3d", "ret_5d", "ret_20d", "ma20_bias",
    "prev_turnover", "prev_amp", "prev_close_pos", "prev_amount",
    "prev_limit_ups", "prev2_limit_ups", "lu_20d",
    "alpha_score", "signal_tags",
})

SIGNAL_ORDER: tuple[str, ...] = (
    "首板弱转强",
    "连板加速",
    "断板反包",
    "竞价弱转强",
    "强势补涨",
    "涨停回踩",
    "强阳洗盘",
    "主线共振",
    "竞价强转弱",
    "追高警示",
    "核按钮风险",
    "爆量分歧",
)


def _is_star_or_bj(thscode: str) -> bool:
    code = thscode.split(".", 1)[0]
    return thscode.endswith(".BJ") or code.startswith(("688", "689", "4", "8", "92"))


def _finite(v: Any) -> float | None:
    return to_float(v)


def _round_opt(v: float | None, nd: int = 4) -> float | None:
    if v is None or not math.isfinite(v):
        return None
    return round(v, nd)


def _clip_pct(v: float) -> float:
    """单只股票竞价涨幅截尾至 [-5%, +5%], 防止一字板拉偏板块均值。"""
    return max(-_CLIP_BOUND, min(_CLIP_BOUND, v))


# ------------------------------------------------------------------ 信号与评分

def compute_signals(row: dict[str, Any]) -> list[dict[str, str]]:
    """计算单只标的命中的全部信号标签 (12项规则独立判定, 不互斥)。"""
    sigs: list[dict[str, str]] = []
    ap = _finite(row.get("auction_pct"))
    if ap is None:
        return sigs

    prev_lu = int(_finite(row.get("prev_limit_ups")) or 0)
    prev2_lu = int(_finite(row.get("prev2_limit_ups")) or 0)
    lu_20d = int(_finite(row.get("lu_20d")) or 0)
    prev_pct = _finite(row.get("prev_pct"))
    prev_to = _finite(row.get("prev_turnover"))
    prev_amp = _finite(row.get("prev_amp"))
    prev_cpos = _finite(row.get("prev_close_pos"))
    ret_20d = _finite(row.get("ret_20d"))
    ind_rel = _finite(row.get("ind_rel_open"))
    rel_ind = _finite(row.get("rel_ind_open"))
    ind_sn = int(_finite(row.get("ind_strong_n")) or 0)
    gn_rel = _finite(row.get("concept_rel_open"))
    rel_gn = _finite(row.get("rel_concept_open"))
    gn_mean_rel = _finite(row.get("concept_mean_rel_open"))
    gn_sn = int(_finite(row.get("concept_strong_n")) or 0)
    unmatched = _finite(row.get("auction_unmatched"))
    unmatched_amt = _finite(row.get("unmatched_amount"))
    delta = _finite(row.get("auction_delta_pct"))
    mult = _finite(row.get("auction_amt_mult"))

    is_s2w = delta is not None and delta <= -1.0

    # ---- 8 个机会信号 ----
    if (
        prev_lu == 1
        and 0.0 <= ap <= 5.5
        and prev_to is not None and 2.0 <= prev_to <= 18.0
        and (ret_20d is None or ret_20d < 35.0)
        and not is_s2w
    ):
        sigs.append({"label": "首板弱转强", "kind": "opp", "tone": "pink"})

    if (
        prev_lu >= 2
        and 1.0 <= ap <= 7.5
        and (unmatched is None or unmatched > 0)
        and not is_s2w
    ):
        sigs.append({"label": "连板加速", "kind": "opp", "tone": "pink"})

    if (
        prev2_lu >= 1
        and prev_lu == 0
        and prev_pct is not None and -6.0 <= prev_pct <= 2.0
        and ap >= 0.5
        and not is_s2w
    ):
        sigs.append({"label": "断板反包", "kind": "opp", "tone": "violet"})

    if delta is not None and delta >= 1.0 and mult is not None and mult >= 1.5 and ap >= -1.0:
        sigs.append({"label": "竞价弱转强", "kind": "opp", "tone": "cyan"})

    ind_dip = ind_rel is not None and ind_rel >= 0.3 and rel_ind is not None and rel_ind <= -1.0
    gn_dip = gn_rel is not None and gn_rel >= 0.3 and rel_gn is not None and rel_gn <= -1.0
    if (
        (ind_dip or gn_dip)
        and -3.5 <= ap <= 0.5
        and prev_to is not None and prev_to <= 6.0
        and prev_amp is not None and prev_amp <= 6.0
    ):
        sigs.append({"label": "强势补涨", "kind": "opp", "tone": "mint"})

    if (
        lu_20d >= 1
        and prev_lu == 0
        and (
            (rel_ind is not None and rel_ind <= -0.5)
            or (rel_gn is not None and rel_gn <= -0.5)
        )
        and -3.5 <= ap <= 0.0
        and prev_to is not None and prev_to <= 8.0
        and prev_amp is not None and prev_amp <= 7.0
    ):
        sigs.append({"label": "涨停回踩", "kind": "opp", "tone": "mint"})

    if (
        prev_pct is not None and 2.5 <= prev_pct <= 7.5
        and prev_cpos is not None and prev_cpos >= 0.65
        and prev_to is not None and prev_to <= 8.0
        and (
            (ind_rel is not None and ind_rel >= 0.0)
            or (gn_mean_rel is not None and gn_mean_rel >= 0.0)
        )
        and -3.0 <= ap <= 0.0
    ):
        sigs.append({"label": "强阳洗盘", "kind": "opp", "tone": "mint"})

    ind_main = ind_sn >= 3 and ind_rel is not None and ind_rel >= 0.5
    gn_main = gn_sn >= 3 and gn_rel is not None and gn_rel >= 0.6
    if (ind_main or gn_main) and ap >= 0.5:
        sigs.append({"label": "主线共振", "kind": "opp", "tone": "violet"})

    # ---- 4 个风控警示 ----
    if is_s2w:
        sigs.append({"label": "竞价强转弱", "kind": "risk", "tone": "danger"})

    if ap >= 5.0 or (ret_20d is not None and ret_20d >= 40.0):
        sigs.append({"label": "追高警示", "kind": "risk", "tone": "warn"})

    if (
        (prev_lu >= 1 or (prev_pct is not None and prev_pct >= 5.0))
        and (
            ap <= -4.0
            or (ap <= -2.0 and unmatched_amt is not None and unmatched_amt <= -5_000_000.0)
        )
    ):
        sigs.append({"label": "核按钮风险", "kind": "risk", "tone": "danger"})

    if prev_to is not None and prev_to >= 15.0 and prev_amp is not None and prev_amp >= 10.0:
        sigs.append({"label": "爆量分歧", "kind": "risk", "tone": "warn"})

    return sigs


def compute_alpha_score(row: dict[str, Any], signals: list[dict[str, str]]) -> float:
    """基于 232 天样本外稳定因子的透明 0~100 综合评分 (行业+概念双轨共振 + 流动性保护)。"""
    score = 50.0
    ind_rel = _finite(row.get("ind_rel_open"))
    rel_ind = _finite(row.get("rel_ind_open"))
    gn_rel = _finite(row.get("concept_rel_open"))
    rel_gn = _finite(row.get("rel_concept_open"))
    gn_mean_rel = _finite(row.get("concept_mean_rel_open"))
    prev_to = _finite(row.get("prev_turnover"))
    prev_amp = _finite(row.get("prev_amp"))
    auction_amt = _finite(row.get("auction_amount"))
    unmatched_amt = _finite(row.get("unmatched_amount"))
    delta = _finite(row.get("auction_delta_pct"))
    mult = _finite(row.get("auction_amt_mult"))

    # 1) 行业 + 概念双轨板块强度 (缺失概念时自动平滑回退至纯行业权重)
    if gn_mean_rel is not None and gn_rel is not None:
        gn_sig: float | None = 0.6 * gn_mean_rel + 0.4 * gn_rel
    else:
        gn_sig = gn_mean_rel if gn_mean_rel is not None else gn_rel

    if gn_sig is not None:
        score += max(-8.0, min(12.0, gn_sig * 10.0))
        if ind_rel is not None:
            score += max(-8.0, min(10.0, ind_rel * 8.0))
            if ind_rel >= 0.2 and (gn_rel is not None and gn_rel >= 0.25):
                score += 4.0  # 行业 + 细分概念双共振奖励
    elif ind_rel is not None:
        score += max(-12.0, min(16.0, ind_rel * 12.0))

    # 2) 个股相对板块折溢价 (行业 + 概念融合)
    if rel_ind is not None and rel_gn is not None:
        rel_blend = 0.55 * rel_ind + 0.45 * rel_gn
        score += max(-16.0, min(18.0, -rel_blend * 5.5))
    elif rel_ind is not None:
        score += max(-16.0, min(18.0, -rel_ind * 5.5))
    elif rel_gn is not None:
        score += max(-16.0, min(18.0, -rel_gn * 5.5))
    else:
        ap = _finite(row.get("auction_pct"))
        if ap is not None:
            score += max(-12.0, min(10.0, -ap * 2.5))

    # 3) 筹码稳定度 (低换手 + 低振幅)
    if prev_to is not None:
        score += max(-12.0, min(8.0, (6.0 - prev_to) * 1.1))
    if prev_amp is not None:
        score += max(-10.0, min(6.0, (6.0 - prev_amp) * 1.0))

    # 4) 流动性保护 (极低竞价额毛刺票轻度扣分, 真实资金承接微加分)
    if auction_amt is not None:
        if auction_amt < 500_000.0:
            score -= 8.0
        elif auction_amt < 1_000_000.0:
            score -= 4.0
        elif auction_amt >= 3_000_000.0:
            score += 2.0

    # 5) 盘口承接 & 9:20→9:25 演变
    if unmatched_amt is not None:
        if unmatched_amt > 0:
            score += 4.0
        elif unmatched_amt < 0:
            score -= 3.0
    if delta is not None:
        if delta <= -1.0:
            score -= 14.0
        elif delta >= 1.0 and (mult is None or mult >= 1.5):
            score += 8.0
    if any(s["kind"] == "risk" for s in signals):
        score -= 6.0
    return round(max(10.0, min(98.0, score)), 1)


# ------------------------------------------------------------------ 本地数据缓存

class LocalEnricher:
    """读取并缓存 TSP 本地行业/概念分类与历史日K特征, 供 9:25 实时与历史重算复用。"""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self._lock = threading.RLock()
        self._hy_cache: tuple[float, dict[str, str]] | None = None
        self._gn_cache: tuple[float, dict[str, tuple[str, ...]]] | None = None
        self._kline_cache: dict[date, dict[str, dict[str, Any]]] = {}
        self._bt_cache: tuple[str, pl.DataFrame] | None = None

    # ---- 行业映射 ----
    def load_industry_map(self) -> dict[str, str]:
        path = self.data_dir / "ext_data" / "ext_hy_ths" / "part.parquet"
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return {}
        with self._lock:
            if self._hy_cache is not None and self._hy_cache[0] == mtime:
                return self._hy_cache[1]
        try:
            df = pl.read_parquet(path)
            sym_col = "symbol" if "symbol" in df.columns else "股票代码"
            ind_col = next((c for c in df.columns if "行业" in c), None)
            if sym_col not in df.columns or ind_col is None:
                return {}
            out: dict[str, str] = {}
            for s, ind in zip(df[sym_col].to_list(), df[ind_col].to_list(), strict=True):
                if s and ind:
                    out[str(s).strip().upper()] = str(ind).strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("auction_surge: 读取同花顺行业表失败: %s", exc)
            return {}
        with self._lock:
            self._hy_cache = (mtime, out)
        return out

    # ---- 概念映射 (自动过滤宽基/大杂烩标签, 仅留成分股 8~150 只的细分题材) ----
    def load_concept_map(self) -> dict[str, tuple[str, ...]]:
        path = self.data_dir / "ext_data" / "ext_gn_ths" / "part.parquet"
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return {}
        with self._lock:
            if self._gn_cache is not None and self._gn_cache[0] == mtime:
                return self._gn_cache[1]
        try:
            df = pl.read_parquet(path)
            sym_col = "symbol" if "symbol" in df.columns else "股票代码"
            gn_col = next((c for c in df.columns if "概念" in c), None)
            if sym_col not in df.columns or gn_col is None:
                return {}
            sym_raw: dict[str, list[str]] = {}
            concept_counts: dict[str, int] = {}
            for s, raw_gn in zip(df[sym_col].to_list(), df[gn_col].to_list(), strict=True):
                if not s or not raw_gn:
                    continue
                sym = str(s).strip().upper()
                seen: set[str] = set()
                items: list[str] = []
                for part in re.split(r"[;；]", str(raw_gn)):
                    c = part.strip()
                    if not c or c in seen:
                        continue
                    seen.add(c)
                    items.append(c)
                    concept_counts[c] = concept_counts.get(c, 0) + 1
                if items:
                    sym_raw[sym] = items
            valid = {
                c for c, cnt in concept_counts.items()
                if _CONCEPT_MIN_SIZE <= cnt <= _CONCEPT_MAX_SIZE
                and not any(k in c for k in _CONCEPT_NOISE_KW)
            }
            out: dict[str, tuple[str, ...]] = {}
            for sym, items in sym_raw.items():
                kept = tuple(c for c in items if c in valid)
                if kept:
                    out[sym] = kept
        except Exception as exc:  # noqa: BLE001
            logger.warning("auction_surge: 读取同花顺概念表失败: %s", exc)
            return {}
        with self._lock:
            self._gn_cache = (mtime, out)
        return out

    # ---- 历史日K特征 (严格 date < target_date, 零未来函数) ----
    def _enriched_days(self) -> list[tuple[date, Path]]:
        root = self.data_dir / "kline_daily_enriched"
        try:
            names = os.listdir(root)
        except OSError:
            return []
        out: list[tuple[date, Path]] = []
        for n in names:
            m = _DATE_DIR_RE.match(n)
            if not m:
                continue
            try:
                d = date.fromisoformat(m.group(1))
            except ValueError:
                continue
            p = root / n
            if p.is_dir():
                out.append((d, p))
        out.sort(key=lambda x: x[0])
        return out

    def load_kline_features(self, target_date: date) -> dict[str, dict[str, Any]]:
        with self._lock:
            cached = self._kline_cache.get(target_date)
            if cached is not None:
                return cached
        days = [(d, p) for d, p in self._enriched_days() if d < target_date]
        if not days:
            return {}
        recent = days[-_HISTORY_LOOKBACK_DAYS:]
        parquets = [str(f) for _, folder in recent for f in sorted(folder.glob("*.parquet"))]
        if not parquets:
            return {}
        try:
            df = (
                pl.scan_parquet(parquets)
                .select([
                    "symbol", "date", "open", "high", "low", "close",
                    "volume", "amount", "turnover_rate", "consecutive_limit_ups",
                ])
                .with_columns([
                    pl.col("symbol").cast(pl.Utf8).str.to_uppercase(),
                    pl.col("date").cast(pl.Date),
                ])
                .sort(["symbol", "date"])
                .collect()
            )
            if df.is_empty():
                return {}
            # 与 TSP get_vol_ma5_baseline 同口径: 仅对 volume > 0 的近 5 日求均量
            vol_ma5_df = (
                df.filter(pl.col("volume").is_not_null() & (pl.col("volume") > 0))
                .group_by("symbol")
                .agg(pl.col("volume").tail(5).mean().alias("vol_ma5"))
            )
            # 对每个标的聚合至 target_date 之前最近一日 (零前视)
            feat = (
                df.with_columns([
                    pl.col("close").shift(1).over("symbol").alias("c_prev1"),
                    pl.col("close").shift(3).over("symbol").alias("c_prev3"),
                    pl.col("close").shift(5).over("symbol").alias("c_prev5"),
                    pl.col("close").shift(20).over("symbol").alias("c_prev20"),
                    pl.col("consecutive_limit_ups").shift(1).over("symbol").alias("prev2_lu"),
                    pl.col("close").rolling_mean(20, min_samples=5).over("symbol").alias("ma20"),
                    (pl.col("consecutive_limit_ups") >= 1)
                    .cast(pl.Int32)
                    .rolling_sum(20, min_samples=1)
                    .over("symbol")
                    .alias("lu_20d"),
                ])
                .group_by("symbol")
                .tail(1)
                .join(vol_ma5_df, on="symbol", how="left")
            )
            out: dict[str, dict[str, Any]] = {}
            for r in feat.to_dicts():
                sym = r["symbol"]
                c = _finite(r.get("close"))
                h = _finite(r.get("high"))
                lo = _finite(r.get("low"))
                c1 = _finite(r.get("c_prev1"))
                c3 = _finite(r.get("c_prev3"))
                c5 = _finite(r.get("c_prev5"))
                c20 = _finite(r.get("c_prev20"))
                ma20 = _finite(r.get("ma20"))
                cpos = (
                    (c - lo) / (h - lo)
                    if (c is not None and h is not None and lo is not None and h > lo)
                    else 0.5
                )

                def _chg(ref: float | None, cur: float | None = c) -> float | None:
                    if cur and ref and ref > 0:
                        return _round_opt((cur / ref - 1.0) * 100.0, 2)
                    return None

                out[sym] = {
                    "prev_pct": _chg(c1),
                    "ret_3d": _chg(c3),
                    "ret_5d": _chg(c5),
                    "ret_20d": _chg(c20),
                    "ma20_bias": _chg(ma20),
                    "prev_turnover": _round_opt(_finite(r.get("turnover_rate")), 2),
                    "prev_amp": (
                        _round_opt(((h - lo) / c) * 100.0, 2)
                        if (h is not None and lo is not None and c and c > 0)
                        else None
                    ),
                    "prev_close_pos": _round_opt(cpos, 3),
                    "prev_amount": _finite(r.get("amount")),
                    "prev_limit_ups": float(int(_finite(r.get("consecutive_limit_ups")) or 0)),
                    "prev2_limit_ups": float(int(_finite(r.get("prev2_lu")) or 0)),
                    "lu_20d": float(int(_finite(r.get("lu_20d")) or 0)),
                    "_vol_ma5": _finite(r.get("vol_ma5")),
                }
        except Exception as exc:  # noqa: BLE001
            logger.warning("auction_surge: 读取历史日K增强特征失败: %s", exc)
            return {}
        with self._lock:
            if len(self._kline_cache) >= 8:
                oldest = next(iter(self._kline_cache))
                del self._kline_cache[oldest]
            self._kline_cache[target_date] = out
        return out

    def preload(self, target_date: date) -> None:
        """09:20 预热本地行业、概念与历史日K特征, 避免 09:25 磁盘 I/O。"""
        self.load_industry_map()
        self.load_concept_map()
        self.load_kline_features(target_date)

    # ---- 全市场快照增强 ----
    def enrich_rows(
        self,
        rows: list[dict[str, Any]],
        target_date: date,
        *,
        baseline_920: dict[str, tuple[float | None, float | None]] | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """对全市场快照注入 9:20 演变 + 行业/概念双共振 + 日K形态 + 12 信号标签 + 综合分。"""
        hy_map = self.load_industry_map()
        gn_map = self.load_concept_map()
        kf_map = self.load_kline_features(target_date)
        has_hy = bool(hy_map)
        has_gn = bool(gn_map)
        has_kline = bool(kf_map)
        has_920 = False

        enriched: list[dict[str, Any]] = []
        # 用于计算市场/行业/概念 9:25 截面统计的普通有效股 (剔除 ST/科创/北交所/零成交)
        mkt_pcts: list[float] = []
        mkt_clip_pcts: list[float] = []
        ind_pcts: dict[str, list[float]] = {}
        ind_strong: dict[str, int] = {}
        gn_pcts: dict[str, list[float]] = {}
        gn_strong: dict[str, int] = {}

        for raw in rows:
            r = dict(raw)
            sym = str(r.get("thscode") or "").upper()
            # 1) 合并 9:20 基线 (若行内已有落盘值优先保留)
            p920 = _finite(r.get("auction_pct_920"))
            a920 = _finite(r.get("auction_amount_920"))
            if p920 is None and baseline_920 and sym in baseline_920:
                p920, a920 = baseline_920[sym]
            ap = _finite(r.get("auction_pct"))
            aa = _finite(r.get("auction_amount"))
            r["auction_pct_920"] = _round_opt(p920, 2)
            r["auction_amount_920"] = a920
            if p920 is not None and ap is not None:
                r["auction_delta_pct"] = _round_opt(ap - p920, 2)
                has_920 = True
            else:
                r["auction_delta_pct"] = _round_opt(_finite(r.get("auction_delta_pct")), 2)
                if r["auction_delta_pct"] is not None:
                    has_920 = True
            if a920 is not None and a920 > 0 and aa is not None and aa > 0:
                r["auction_amt_mult"] = _round_opt(aa / a920, 2)
            else:
                r["auction_amt_mult"] = _round_opt(_finite(r.get("auction_amt_mult")), 2)

            # 2) 注入行业与历史日K特征
            ind = hy_map.get(sym) if has_hy else None
            r["industry"] = ind or ""
            kf = kf_map.get(sym)
            if kf is not None:
                for k, v in kf.items():
                    if not k.startswith("_"):
                        r[k] = v
                vol_ma5 = kf.get("_vol_ma5")
                av = _finite(r.get("auction_volume"))
                # 与 TSP「全市场竞价扫描」完全同口径: (竞价量(手) × 240) / 前5个有效交易日均量(手)
                r["calc_vol_ratio"] = (
                    _round_opt((av * 240.0) / vol_ma5, 2)
                    if (av is not None and av > 0 and vol_ma5 and vol_ma5 > 0)
                    else None
                )
            else:
                for fname, dtype, _, _ in ENRICHED_FIELDS:
                    if fname not in ("industry", "top_concept", "alpha_score", "signal_tags"):
                        r.setdefault(fname, None if dtype == "float" else "")

            enriched.append(r)

            # 3) 累计全市场 & 行业 & 概念截面 (截尾 [-5%, +5%] 去极值)
            name = str(r.get("name") or "")
            if (
                ap is not None
                and (_finite(r.get("auction_price")) or 0) > 0
                and (_finite(r.get("auction_volume")) or 0) > 0
                and "ST" not in name.upper()
                and not _is_star_or_bj(sym)
            ):
                ap_clip = _clip_pct(ap)
                mkt_pcts.append(ap)
                mkt_clip_pcts.append(ap_clip)
                if ind:
                    ind_pcts.setdefault(ind, []).append(ap_clip)
                    if ap >= 1.5:
                        ind_strong[ind] = ind_strong.get(ind, 0) + 1
                if has_gn:
                    for c in gn_map.get(sym, ()):
                        gn_pcts.setdefault(c, []).append(ap_clip)
                        if ap >= 1.5:
                            gn_strong[c] = gn_strong.get(c, 0) + 1

        mkt_avg = sum(mkt_pcts) / len(mkt_pcts) if mkt_pcts else None
        mkt_clip_avg = sum(mkt_clip_pcts) / len(mkt_clip_pcts) if mkt_clip_pcts else None
        mkt_sorted = sorted(mkt_pcts)
        mkt_med = mkt_sorted[len(mkt_sorted) // 2] if mkt_sorted else None
        red_ratio = (
            round(sum(1 for x in mkt_pcts if x > 0) / len(mkt_pcts) * 100.0, 1)
            if mkt_pcts else None
        )

        ind_stats: dict[str, tuple[float, float, int, int]] = {}
        gn_stats: dict[str, tuple[float, float, int, int]] = {}
        if mkt_clip_avg is not None:
            for ind_name, vals in ind_pcts.items():
                avg_v = sum(vals) / len(vals)
                ind_stats[ind_name] = (
                    avg_v, avg_v - mkt_clip_avg, ind_strong.get(ind_name, 0), len(vals),
                )
            for c_name, vals in gn_pcts.items():
                if len(vals) < _CONCEPT_MIN_ACTIVE:
                    continue
                avg_v = sum(vals) / len(vals)
                gn_stats[c_name] = (
                    avg_v, avg_v - mkt_clip_avg, gn_strong.get(c_name, 0), len(vals),
                )

        # 4) 回填行业与概念截面字段、计算信号标签与综合分
        mkt_sig_counts: dict[str, int] = {}
        for r in enriched:
            sym = str(r.get("thscode") or "").upper()
            ind = r.get("industry") or ""
            ap = _finite(r.get("auction_pct"))
            st = ind_stats.get(ind)
            if st is not None:
                ind_avg, ind_rel, strong_n, _cnt = st
                r["ind_open_avg"] = _round_opt(ind_avg, 2)
                r["ind_rel_open"] = _round_opt(ind_rel, 2)
                r["rel_ind_open"] = _round_opt(ap - ind_avg, 2) if ap is not None else None
                r["ind_strong_n"] = float(strong_n)
            else:
                r["ind_open_avg"] = None
                r["ind_rel_open"] = None
                r["rel_ind_open"] = None
                r["ind_strong_n"] = None

            matched_gn = [c for c in gn_map.get(sym, ()) if c in gn_stats] if has_gn else []
            if matched_gn:
                best_c = max(
                    matched_gn,
                    key=lambda c: (gn_stats[c][0], gn_stats[c][2], c),
                )
                c_avg, c_rel, c_sn, _c_cnt = gn_stats[best_c]
                c_mean_rel = sum(gn_stats[c][1] for c in matched_gn) / len(matched_gn)
                r["top_concept"] = best_c
                r["concept_open_avg"] = _round_opt(c_avg, 2)
                r["concept_rel_open"] = _round_opt(c_rel, 2)
                r["rel_concept_open"] = _round_opt(ap - c_avg, 2) if ap is not None else None
                r["concept_mean_rel_open"] = _round_opt(c_mean_rel, 2)
                r["concept_strong_n"] = float(c_sn)
            else:
                r["top_concept"] = ""
                r["concept_open_avg"] = None
                r["concept_rel_open"] = None
                r["rel_concept_open"] = None
                r["concept_mean_rel_open"] = None
                r["concept_strong_n"] = None

            sigs = compute_signals(r)
            r["signals"] = sigs
            r["signal_tags"] = ",".join(s["label"] for s in sigs)
            r["alpha_score"] = compute_alpha_score(r, sigs)

            # 全市场机会统计 (仅计正常可交易主板/创业板非 ST)
            name = str(r.get("name") or "")
            if (
                ap is not None
                and (_finite(r.get("auction_volume")) or 0) > 0
                and "ST" not in name.upper()
                and not _is_star_or_bj(sym)
            ):
                for s in sigs:
                    lbl = s["label"]
                    mkt_sig_counts[lbl] = mkt_sig_counts.get(lbl, 0) + 1

        top_industries = [
            {
                "name": ind_name.split("-", 1)[0] if "-" in ind_name else ind_name,
                "full": ind_name,
                "avg": round(avg_v, 2),
                "rel": round(rel_v, 2),
                "strong_n": strong_n,
                "count": cnt,
            }
            for ind_name, (avg_v, rel_v, strong_n, cnt) in sorted(
                ((k, v) for k, v in ind_stats.items() if v[3] >= _CONCEPT_MIN_ACTIVE),
                key=lambda kv: kv[1][0],
                reverse=True,
            )[:3]
        ]

        top_concepts = [
            {
                "name": c_name,
                "avg": round(avg_v, 2),
                "rel": round(rel_v, 2),
                "strong_n": strong_n,
                "count": cnt,
            }
            for c_name, (avg_v, rel_v, strong_n, cnt) in sorted(
                gn_stats.items(),
                key=lambda kv: kv[1][0],
                reverse=True,
            )[:3]
        ]

        summary = {
            "med_pct": _round_opt(mkt_med, 2),
            "avg_pct": _round_opt(mkt_avg, 2),
            "red_ratio": red_ratio,
            "total_stocks": len(mkt_pcts),
            "top_industries": top_industries,
            "top_concepts": top_concepts,
            "signals": {
                k: mkt_sig_counts[k] for k in SIGNAL_ORDER if mkt_sig_counts.get(k, 0) > 0
            },
            "has_kline": has_kline,
            "has_industry": has_hy,
            "has_concept": has_gn,
            "has_920": has_920,
        }
        return enriched, summary

    # ------------------------------------------------------------------ 历史回测引擎
    def _load_backtest_panel(self) -> pl.DataFrame:
        days = self._enriched_days()
        if len(days) < 30:
            raise ValueError("本地 kline_daily_enriched 历史日K不足 30 个交易日，无法回测")
        key = f"{days[-1][0].isoformat()}:{len(days)}"
        with self._lock:
            if self._bt_cache is not None and self._bt_cache[0] == key:
                return self._bt_cache[1]

        parquets = [str(f) for _, folder in days for f in sorted(folder.glob("*.parquet"))]
        df = (
            pl.scan_parquet(parquets)
            .select([
                "symbol", "date", "open", "high", "low", "close",
                "volume", "amount", "turnover_rate", "consecutive_limit_ups",
            ])
            .with_columns([
                pl.col("symbol").cast(pl.Utf8).str.to_uppercase(),
                pl.col("date").cast(pl.Date),
            ])
            .sort(["symbol", "date"])
            .collect()
        )

        # 合并股票名称与流通股本
        inst_path = self.data_dir / "instruments" / "instruments.parquet"
        if inst_path.is_file():
            inst = (
                pl.read_parquet(inst_path)
                .select(["symbol", "name", "float_shares"])
                .with_columns(pl.col("symbol").cast(pl.Utf8).str.to_uppercase())
            )
            df = df.join(inst, on="symbol", how="left")
        else:
            df = df.with_columns([
                pl.lit("").alias("name"),
                pl.lit(None, dtype=pl.Float64).alias("float_shares"),
            ])

        hy_map = self.load_industry_map()
        if hy_map:
            hy_df = pl.DataFrame({"symbol": list(hy_map.keys()), "industry": list(hy_map.values())})
            df = df.join(hy_df, on="symbol", how="left")
        else:
            df = df.with_columns(pl.lit("").alias("industry"))
        df = df.with_columns(pl.col("industry").fill_null(""))

        # 严格前视隔离的特征计算
        df = df.with_columns([
            pl.col("close").shift(1).over("symbol").alias("pre_close_price"),
            pl.col("high").shift(1).over("symbol").alias("prev_high"),
            pl.col("low").shift(1).over("symbol").alias("prev_low"),
            pl.col("amount").shift(1).over("symbol").alias("prev_amount"),
            pl.col("turnover_rate").shift(1).over("symbol").alias("prev_turnover"),
            pl.col("consecutive_limit_ups").shift(1).over("symbol").cast(pl.Float64).alias("prev_limit_ups"),
            pl.col("consecutive_limit_ups").shift(2).over("symbol").cast(pl.Float64).alias("prev2_limit_ups"),
            (
                (pl.col("consecutive_limit_ups") >= 1)
                .cast(pl.Float64)
                .shift(1)
                .rolling_sum(20)
                .over("symbol")
                .alias("lu_20d")
            ),
            pl.col("close").shift(2).over("symbol").alias("c2"),
            pl.col("close").shift(4).over("symbol").alias("c4"),
            pl.col("close").shift(6).over("symbol").alias("c6"),
            pl.col("close").shift(21).over("symbol").alias("c21"),
            pl.col("close").shift(1).rolling_mean(20).over("symbol").alias("ma20"),
            pl.col("close").shift(-1).over("symbol").alias("next_close"),
            pl.col("high").shift(-1).over("symbol").alias("next_high"),
        ])

        df = df.with_columns([
            pl.col("symbol").alias("thscode"),
            pl.col("symbol").str.split(".").list.first().alias("ticker"),
            pl.col("open").alias("auction_price"),
            pl.col("open").alias("open_price"),
            ((pl.col("open") / pl.col("pre_close_price") - 1.0) * 100.0).alias("auction_pct"),
            ((pl.col("pre_close_price") / pl.col("c2") - 1.0) * 100.0).alias("prev_pct"),
            ((pl.col("pre_close_price") / pl.col("c4") - 1.0) * 100.0).alias("ret_3d"),
            ((pl.col("pre_close_price") / pl.col("c6") - 1.0) * 100.0).alias("ret_5d"),
            ((pl.col("pre_close_price") / pl.col("c21") - 1.0) * 100.0).alias("ret_20d"),
            ((pl.col("pre_close_price") / pl.col("ma20") - 1.0) * 100.0).alias("ma20_bias"),
            (pl.col("pre_close_price") * pl.col("float_shares")).alias("float_market_cap"),
            (
                ((pl.col("prev_high") - pl.col("prev_low")) / pl.col("pre_close_price")) * 100.0
            ).alias("prev_amp"),
            pl.when(pl.col("prev_high") > pl.col("prev_low"))
            .then(
                (pl.col("pre_close_price") - pl.col("prev_low"))
                / (pl.col("prev_high") - pl.col("prev_low"))
            )
            .otherwise(0.5)
            .alias("prev_close_pos"),
            (pl.col("close") / pl.col("open") - 1.0).alias("t0"),
            (pl.col("next_close") / pl.col("close") - 1.0).alias("t1"),
            (pl.col("next_close") / pl.col("open") - 1.0).alias("total"),
            (pl.col("next_high") / pl.col("open") - 1.0).alias("max_t1"),
        ])

        all_dates = sorted(df["date"].unique().to_list())
        valid_dates = all_dates[25:-1]
        df = df.filter(
            pl.col("date").is_in(valid_dates)
            & (pl.col("open") > 0)
            & (pl.col("close") > 0)
            & (pl.col("volume") > 0)
            & pl.col("auction_pct").is_not_null()
            & pl.col("t0").is_not_null()
            & pl.col("total").is_not_null()
        )

        # 计算行业、概念与市场截面 (同实盘口径: 普通主板/创业板非 ST 股票, 截尾 [-5%, +5%])
        df = df.with_columns(
            pl.col("auction_pct").clip(-_CLIP_BOUND, _CLIP_BOUND).alias("_ap_clip"),
        )
        normal = df.filter(
            ~pl.col("thscode").str.ends_with(".BJ")
            & ~pl.col("ticker").str.starts_with("688")
            & ~pl.col("ticker").str.starts_with("689")
            & ~pl.col("name").fill_null("").str.to_uppercase().str.contains("ST")
        )
        ind_agg = (
            normal.filter(pl.col("industry") != "")
            .group_by(["date", "industry"])
            .agg([
                pl.len().alias("_ind_n"),
                pl.col("_ap_clip").mean().alias("ind_open_avg"),
                (pl.col("auction_pct") >= 1.5).sum().cast(pl.Float64).alias("ind_strong_n"),
            ])
        )
        mkt_agg = normal.group_by("date").agg([
            pl.col("_ap_clip").mean().alias("_mkt_open_avg"),
            pl.col("t0").mean().alias("_mkt_t0"),
            pl.col("total").mean().alias("_mkt_tot"),
        ])
        df = df.join(ind_agg, on=["date", "industry"], how="left").join(
            mkt_agg, on="date", how="left",
        )

        # 概念双轨截面 (清洗后 8~150 成分股细分题材)
        gn_map = self.load_concept_map()
        if gn_map:
            gn_syms: list[str] = []
            gn_names: list[str] = []
            for sym, concepts in gn_map.items():
                for c in concepts:
                    gn_syms.append(sym)
                    gn_names.append(c)
            gn_pairs = pl.DataFrame({"thscode": gn_syms, "concept": gn_names})
            gn_daily = (
                normal.select(["date", "thscode", "auction_pct", "_ap_clip"])
                .join(gn_pairs, on="thscode", how="inner")
            )
            c_stats = (
                gn_daily.group_by(["date", "concept"])
                .agg([
                    pl.len().alias("_gn_n"),
                    pl.col("_ap_clip").mean().alias("_gn_avg"),
                    (pl.col("auction_pct") >= 1.5).sum().cast(pl.Float64).alias("_gn_strong_n"),
                ])
                .filter(pl.col("_gn_n") >= _CONCEPT_MIN_ACTIVE)
            )
            sym_gn = (
                gn_daily.select(["date", "thscode", "concept"])
                .join(c_stats, on=["date", "concept"], how="inner")
                .sort(
                    ["date", "thscode", "_gn_avg", "_gn_strong_n", "concept"],
                    descending=[False, False, True, True, False],
                )
                .group_by(["date", "thscode"])
                .agg([
                    pl.col("concept").first().alias("top_concept"),
                    pl.col("_gn_avg").first().alias("concept_open_avg"),
                    pl.col("_gn_strong_n").first().alias("concept_strong_n"),
                    pl.col("_gn_avg").mean().alias("_gn_mean_avg"),
                ])
            )
            df = df.join(sym_gn, on=["date", "thscode"], how="left")
            df = df.with_columns(pl.col("top_concept").fill_null(""))
        else:
            df = df.with_columns([
                pl.lit("").alias("top_concept"),
                pl.lit(None, dtype=pl.Float64).alias("concept_open_avg"),
                pl.lit(None, dtype=pl.Float64).alias("concept_strong_n"),
                pl.lit(None, dtype=pl.Float64).alias("_gn_mean_avg"),
            ])

        df = df.with_columns([
            (pl.col("ind_open_avg") - pl.col("_mkt_open_avg")).alias("ind_rel_open"),
            (pl.col("auction_pct") - pl.col("ind_open_avg")).alias("rel_ind_open"),
            (pl.col("concept_open_avg") - pl.col("_mkt_open_avg")).alias("concept_rel_open"),
            (pl.col("auction_pct") - pl.col("concept_open_avg")).alias("rel_concept_open"),
            (pl.col("_gn_mean_avg") - pl.col("_mkt_open_avg")).alias("concept_mean_rel_open"),
            (pl.col("t0") - pl.col("_mkt_t0")).alias("t0_ex"),
            (pl.col("total") - pl.col("_mkt_tot")).alias("tot_ex"),
        ])

        # 向量化计算双轨共振 alpha_score 与信号标签 (与实盘口径对齐)
        gn_sig_expr = (
            pl.when(
                pl.col("concept_mean_rel_open").is_not_null()
                & pl.col("concept_rel_open").is_not_null()
            )
            .then(0.6 * pl.col("concept_mean_rel_open") + 0.4 * pl.col("concept_rel_open"))
            .otherwise(pl.coalesce([pl.col("concept_mean_rel_open"), pl.col("concept_rel_open")]))
        )
        sector_score_expr = (
            pl.when(gn_sig_expr.is_not_null())
            .then(
                (gn_sig_expr * 10.0).clip(-8.0, 12.0)
                + (pl.col("ind_rel_open").fill_null(0.0) * 8.0).clip(-8.0, 10.0)
                + pl.when(
                    (pl.col("ind_rel_open") >= 0.2) & (pl.col("concept_rel_open") >= 0.25)
                ).then(4.0).otherwise(0.0)
            )
            .otherwise((pl.col("ind_rel_open").fill_null(0.0) * 12.0).clip(-12.0, 16.0))
        )
        rel_blend_expr = (
            pl.when(pl.col("rel_ind_open").is_not_null() & pl.col("rel_concept_open").is_not_null())
            .then(0.55 * pl.col("rel_ind_open") + 0.45 * pl.col("rel_concept_open"))
            .otherwise(
                pl.coalesce([pl.col("rel_ind_open"), pl.col("rel_concept_open")]).fill_null(0.0),
            )
        )
        df = df.with_columns([
            (
                pl.lit(50.0)
                + sector_score_expr
                + (-rel_blend_expr * 5.5).clip(-16.0, 18.0)
                + ((6.0 - pl.col("prev_turnover").fill_null(6.0)) * 1.1).clip(-12.0, 8.0)
                + ((6.0 - pl.col("prev_amp").fill_null(6.0)) * 1.0).clip(-10.0, 6.0)
            ).clip(10.0, 98.0).round(1).alias("alpha_score"),
            pl.concat_str([
                pl.when(
                    (pl.col("prev_limit_ups") == 1)
                    & pl.col("auction_pct").is_between(0.0, 5.5)
                    & pl.col("prev_turnover").is_between(2.0, 18.0)
                    & (pl.col("ret_20d").fill_null(0.0) < 35.0)
                ).then(pl.lit("首板弱转强,")).otherwise(pl.lit("")),
                pl.when(
                    (pl.col("prev_limit_ups") >= 2)
                    & pl.col("auction_pct").is_between(1.0, 7.5)
                ).then(pl.lit("连板加速,")).otherwise(pl.lit("")),
                pl.when(
                    (pl.col("prev2_limit_ups") >= 1)
                    & (pl.col("prev_limit_ups") == 0)
                    & pl.col("prev_pct").is_between(-6.0, 2.0)
                    & (pl.col("auction_pct") >= 0.5)
                ).then(pl.lit("断板反包,")).otherwise(pl.lit("")),
                pl.when(
                    (
                        ((pl.col("ind_rel_open") >= 0.3) & (pl.col("rel_ind_open") <= -1.0))
                        | (
                            (pl.col("concept_rel_open") >= 0.3)
                            & (pl.col("rel_concept_open") <= -1.0)
                        )
                    )
                    & pl.col("auction_pct").is_between(-3.5, 0.5)
                    & (pl.col("prev_turnover") <= 6.0)
                    & (pl.col("prev_amp") <= 6.0)
                ).then(pl.lit("强势补涨,")).otherwise(pl.lit("")),
                pl.when(
                    (pl.col("lu_20d") >= 1)
                    & (pl.col("prev_limit_ups") == 0)
                    & ((pl.col("rel_ind_open") <= -0.5) | (pl.col("rel_concept_open") <= -0.5))
                    & pl.col("auction_pct").is_between(-3.5, 0.0)
                    & (pl.col("prev_turnover") <= 8.0)
                    & (pl.col("prev_amp") <= 7.0)
                ).then(pl.lit("涨停回踩,")).otherwise(pl.lit("")),
                pl.when(
                    pl.col("prev_pct").is_between(2.5, 7.5)
                    & (pl.col("prev_close_pos") >= 0.65)
                    & (pl.col("prev_turnover") <= 8.0)
                    & ((pl.col("ind_rel_open") >= 0.0) | (pl.col("concept_mean_rel_open") >= 0.0))
                    & pl.col("auction_pct").is_between(-3.0, 0.0)
                ).then(pl.lit("强阳洗盘,")).otherwise(pl.lit("")),
                pl.when(
                    (
                        ((pl.col("ind_strong_n") >= 3) & (pl.col("ind_rel_open") >= 0.5))
                        | ((pl.col("concept_strong_n") >= 3) & (pl.col("concept_rel_open") >= 0.6))
                    )
                    & (pl.col("auction_pct") >= 0.5)
                ).then(pl.lit("主线共振,")).otherwise(pl.lit("")),
            ]).str.strip_chars_end(",").alias("signal_tags"),
        ])

        with self._lock:
            self._bt_cache = (key, df)
        return df

    def backtest_strategy(
        self, raw_strategy: dict[str, Any], *, max_days: int = 232,
    ) -> dict[str, Any]:
        """对任意策略在本地历史日K上做 Polars 向量化回测 (自动拆分 IS/OOS)。"""
        s = validate_strategy(raw_strategy)
        panel = self._load_backtest_panel()

        all_dates = sorted(panel["date"].unique().to_list())
        if max_days > 0 and len(all_dates) > max_days:
            all_dates = all_dates[-max_days:]
            panel = panel.filter(pl.col("date").is_in(all_dates))

        mid_date = all_dates[len(all_dates) // 2]
        last120 = set(all_dates[-120:])

        # 过滤可买标的 (开盘一字板买不到, 排除 |auction_pct| > 8.5%)
        expr: pl.Expr = pl.col("auction_pct").is_between(-8.5, 8.5)
        base = s["base"]
        if base.get("exclude_st"):
            expr = expr & ~pl.col("name").fill_null("").str.to_uppercase().str.contains("ST")
        if base.get("exclude_star_bj"):
            expr = (
                expr
                & ~pl.col("thscode").str.ends_with(".BJ")
                & ~pl.col("ticker").str.starts_with("30")
                & ~pl.col("ticker").str.starts_with("688")
                & ~pl.col("ticker").str.starts_with("689")
                & ~pl.col("ticker").str.starts_with("4")
                & ~pl.col("ticker").str.starts_with("8")
                & ~pl.col("ticker").str.starts_with("92")
            )
        cap = base.get("float_cap") or {}
        if cap.get("enabled"):
            lo, hi = cap.get("min"), cap.get("max")
            expr = expr & pl.col("float_market_cap").is_not_null()
            if lo is not None:
                expr = expr & (pl.col("float_market_cap") >= lo)
            if hi is not None:
                expr = expr & (pl.col("float_market_cap") <= hi)

        skipped_fields: list[str] = []
        for cond in s["conditions"]:
            field = cond["field"]
            if field not in BACKTEST_SUPPORTED_FIELDS:
                if field not in skipped_fields:
                    skipped_fields.append(field)
                continue
            op = cond["op"]
            val = cond["value"]
            col = pl.col(field)
            if op == "gt":
                expr = expr & (col > val)
            elif op == "gte":
                expr = expr & (col >= val)
            elif op == "lt":
                expr = expr & (col < val)
            elif op == "lte":
                expr = expr & (col <= val)
            elif op == "eq":
                expr = expr & (col == val)
            elif op == "ne":
                expr = expr & (col != val)
            elif op == "between":
                expr = expr & col.is_between(val, cond["value2"])
            elif op == "contains":
                expr = expr & col.fill_null("").str.contains(str(val), literal=True)
            elif op == "contains_any":
                toks = [t.strip() for t in re.split(r"[,，|]", str(val)) if t.strip()]
                if toks:
                    expr = expr & pl.any_horizontal([
                        col.fill_null("").str.contains(t, literal=True) for t in toks
                    ])
            elif op == "not_contains":
                expr = expr & ~col.fill_null("").str.contains(str(val), literal=True)
            elif op == "startswith":
                expr = expr & col.fill_null("").str.starts_with(str(val))
            elif op == "not_startswith":
                expr = expr & ~col.fill_null("").str.starts_with(str(val))

        sort_field = s["sort"]["field"]
        sort_desc = bool(s["sort"]["desc"])
        if sort_field not in BACKTEST_SUPPORTED_FIELDS:
            if sort_field not in skipped_fields:
                skipped_fields.append(sort_field)
            sort_field, sort_desc = "alpha_score", True

        limit = s.get("limit") or 15
        sub = panel.filter(expr & pl.col(sort_field).is_not_null())
        if sub.is_empty():
            empty = {
                "days": 0, "picks": 0, "per_day": 0.0,
                "t0": None, "t0_win": None, "t0_ex": None, "day_ex_win": None,
                "t1": None, "t1_win": None,
                "tot": None, "tot_win": None, "tot_ex": None, "max_t1_1pct": None,
            }
            return {
                "date_range": [all_dates[0].isoformat(), all_dates[-1].isoformat()],
                "total_days": len(all_dates),
                "skipped_fields": skipped_fields,
                "d120": empty, "d232": empty, "is": empty, "oos": empty,
            }

        top = (
            sub.sort(["date", sort_field, "thscode"], descending=[False, sort_desc, False])
            .group_by("date", maintain_order=True)
            .head(limit)
        )

        def summarize(part: pl.DataFrame) -> dict[str, Any]:
            if part.is_empty():
                return {
                    "days": 0, "picks": 0, "per_day": 0.0,
                    "t0": None, "t0_win": None, "t0_ex": None, "day_ex_win": None,
                    "t1": None, "t1_win": None,
                    "tot": None, "tot_win": None, "tot_ex": None, "max_t1_1pct": None,
                }
            d_cnt = int(part["date"].n_unique())
            daily = part.group_by("date").agg(pl.col("t0_ex").mean().alias("d_ex"))
            return {
                "days": d_cnt,
                "picks": len(part),
                "per_day": round(len(part) / max(d_cnt, 1), 1),
                "t0": round(float(part["t0"].mean()) * 100.0, 2),
                "t0_win": round(float((part["t0"] > 0).mean()) * 100.0, 1),
                "t0_ex": round(float(part["t0_ex"].mean()) * 100.0, 2),
                "day_ex_win": round(float((daily["d_ex"] > 0).mean()) * 100.0, 1),
                "t1": round(float(part["t1"].mean()) * 100.0, 2),
                "t1_win": round(float((part["t1"] > 0).mean()) * 100.0, 1),
                "tot": round(float(part["total"].mean()) * 100.0, 2),
                "tot_win": round(float((part["total"] > 0).mean()) * 100.0, 1),
                "tot_ex": round(float(part["tot_ex"].mean()) * 100.0, 2),
                "max_t1_1pct": round(float((part["max_t1"] > 0.01).mean()) * 100.0, 1),
            }

        return {
            "date_range": [all_dates[0].isoformat(), all_dates[-1].isoformat()],
            "total_days": len(all_dates),
            "skipped_fields": skipped_fields,
            "d120": summarize(top.filter(pl.col("date").is_in(list(last120)))),
            "d232": summarize(top),
            "is": summarize(top.filter(pl.col("date") < mid_date)),
            "oos": summarize(top.filter(pl.col("date") >= mid_date)),
        }
