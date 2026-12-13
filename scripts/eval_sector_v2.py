"""竞价截面统计 V1 vs V2 离线 232 日 A/B 对比评测脚本。

用法 (使用 TSP 后端 Python 运行时)::

    uv run --project ..\\tick-stock-panel\\backend python scripts/eval_sector_v2.py \\
        --data-dir ..\\tick-stock-panel\\data --days 232 --shrink-k 3 5 8

对比 4 组方案在 5 套预设策略上的全样本、前半段、后半段收益、超额与因子 Rank IC:
- V1:   现有 ±5% 截尾均值基准 (作为对照组)
- V2-A: 收缩中位数基准 (ind_rel_open / concept_rel_open / rel_* 改用收缩中位数)
- V2-B: V2-A + V2 heat_g 排序 + alpha_score 中位数口径重算
- V2-C: V2-B + alpha_score 融入板块广度 (strong_ratio/red_ratio) 与涨停共振 (near_limit_ratio)
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TSP = ROOT.parent / "tick-stock-panel" / "backend"
DEFAULT_DATA_DIR = ROOT.parent / "tick-stock-panel" / "data"


def _bootstrap_imports() -> None:
    tsp = Path(os.environ.get("TSP_BACKEND") or DEFAULT_TSP)
    for p in (str(ROOT), str(tsp)):
        if p not in sys.path:
            sys.path.insert(0, p)


def _rank_ic(panel: Any, score_col: str = "alpha_score") -> tuple[float | None, float | None]:
    """计算每日横截面 Spearman Rank IC 均值与 ICIR (score_col vs t0_ex)。"""
    import polars as pl

    valid = panel.filter(
        pl.col(score_col).is_not_null() & pl.col("t0_ex").is_not_null()
    ).select(["date", score_col, "t0_ex"])
    if valid.is_empty():
        return None, None
    daily = (
        valid.with_columns([
            pl.col(score_col).rank().over("date").alias("_rs"),
            pl.col("t0_ex").rank().over("date").alias("_rt"),
        ])
        .group_by("date")
        .agg(pl.corr("_rs", "_rt").alias("ic"))
        .filter(pl.col("ic").is_not_null() & pl.col("ic").is_finite())
    )
    if daily.is_empty():
        return None, None
    mean_ic = float(daily["ic"].mean())
    std_ic = float(daily["ic"].std() or 0.0)
    icir = mean_ic / std_ic if std_ic > 1e-9 else None
    return round(mean_ic, 4), (round(icir, 3) if icir is not None else None)


def _with_v2_columns(panel: Any, *, with_breadth_score: bool) -> Any:
    """基于 panel 已计算的 V2 收缩中位数/广度列, 重写相对强弱、折溢价与 alpha_score。"""
    import polars as pl

    df = panel.with_columns([
        (pl.col("ind_open_median") - pl.col("_mkt_med")).alias("ind_rel_open"),
        (pl.col("auction_pct") - pl.col("ind_open_median")).alias("rel_ind_open"),
        (pl.col("concept_open_median") - pl.col("_mkt_med")).alias("concept_rel_open"),
        (pl.col("auction_pct") - pl.col("concept_open_median")).alias("rel_concept_open"),
        (pl.col("_gn_mean_med_adj") - pl.col("_mkt_med")).alias("concept_mean_rel_open"),
    ])

    gn_sig = (
        pl.when(
            pl.col("concept_mean_rel_open").is_not_null()
            & pl.col("concept_rel_open").is_not_null()
        )
        .then(0.6 * pl.col("concept_mean_rel_open") + 0.4 * pl.col("concept_rel_open"))
        .otherwise(pl.coalesce([pl.col("concept_mean_rel_open"), pl.col("concept_rel_open")]))
    )
    sector_score = (
        pl.when(gn_sig.is_not_null())
        .then(
            (gn_sig * 10.0).clip(-8.0, 12.0)
            + (pl.col("ind_rel_open").fill_null(0.0) * 8.0).clip(-8.0, 10.0)
            + pl.when(
                (pl.col("ind_rel_open") >= 0.2) & (pl.col("concept_rel_open") >= 0.25)
            ).then(4.0).otherwise(0.0)
        )
        .otherwise((pl.col("ind_rel_open").fill_null(0.0) * 12.0).clip(-12.0, 16.0))
    )
    rel_blend = (
        pl.when(pl.col("rel_ind_open").is_not_null() & pl.col("rel_concept_open").is_not_null())
        .then(0.55 * pl.col("rel_ind_open") + 0.45 * pl.col("rel_concept_open"))
        .otherwise(
            pl.coalesce([pl.col("rel_ind_open"), pl.col("rel_concept_open")]).fill_null(0.0),
        )
    )
    breadth_bonus = pl.lit(0.0)
    if with_breadth_score:
        strong_r = pl.coalesce(
            [pl.col("concept_strong_ratio"), pl.col("ind_strong_ratio")],
        ).fill_null(0.0)
        red_r = pl.coalesce(
            [pl.col("concept_red_ratio"), pl.col("ind_red_ratio")],
        ).fill_null(50.0)
        near_r = pl.coalesce(
            [pl.col("concept_near_limit_ratio"), pl.col("ind_near_limit_ratio")],
        ).fill_null(0.0)
        breadth_bonus = (
            ((strong_r - 15.0) * 0.12).clip(-3.0, 5.0)
            + ((red_r - 50.0) * 0.06).clip(-3.0, 3.0)
            + (near_r * 0.15).clip(0.0, 4.0)
        )

    return df.with_columns(
        (
            pl.lit(50.0)
            + sector_score
            + breadth_bonus
            + (-rel_blend * 5.5).clip(-16.0, 18.0)
            + ((6.0 - pl.col("prev_turnover").fill_null(6.0)) * 1.1).clip(-12.0, 8.0)
            + ((6.0 - pl.col("prev_amp").fill_null(6.0)) * 1.0).clip(-10.0, 6.0)
        ).clip(10.0, 98.0).round(1).alias("alpha_score"),
    )


def _run_on_panel(
    enricher: Any, panel: Any, strategy: dict[str, Any], max_days: int,
) -> dict[str, Any]:
    """注入指定 panel 复用 backtest_strategy 的条件、排序与汇总逻辑。"""
    orig_loader = enricher._load_backtest_panel
    enricher._load_backtest_panel = lambda **_kw: panel
    try:
        return enricher.backtest_strategy(strategy, max_days=max_days)
    finally:
        enricher._load_backtest_panel = orig_loader


def _fmt(v: float | None, suffix: str = "%") -> str:
    if v is None:
        return "-"
    return f"{v:+.2f}{suffix}" if suffix == "%" else f"{v:.1f}"


def main() -> None:
    parser = argparse.ArgumentParser(description="竞价截面 V1 vs V2 本地 232 日 A/B 对比评测")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="TSP 数据目录 (含 kline_daily_enriched / ext_data / instruments)",
    )
    parser.add_argument("--days", type=int, default=232, help="回测交易日数 (默认 232)")
    parser.add_argument(
        "--shrink-k",
        type=float,
        nargs="+",
        default=[8.0],
        help="小样本收缩系数 k 列表, 例: --shrink-k 3 5 8",
    )
    args = parser.parse_args()

    _bootstrap_imports()
    from backend.enrich import LocalEnricher
    from backend.strategy import PRESETS

    enr = LocalEnricher(args.data_dir)
    for k in args.shrink_k:
        print(f"\n==================== shrink_k = {k} (days={args.days}) ====================")
        base_panel = enr._load_backtest_panel(shrink_k=k)
        variants = [
            ("V1(±5%截尾)", base_panel),
            ("V2-B(收缩中位+heat)", _with_v2_columns(base_panel, with_breadth_score=False)),
            ("V2-C(V2-B+广度共振分)", _with_v2_columns(base_panel, with_breadth_score=True)),
        ]
        for label, pnl in variants:
            ic, icir = _rank_ic(pnl)
            print(f"[{label}] 横截面 Rank IC(alpha_score vs t0_ex) = {ic}, ICIR = {icir}")

        for strat in PRESETS:
            print(f"\n--- 策略: {strat['name']} ({strat['id']}) ---")
            hdr = (
                f"{'版本':<22} | {'区间':<4} | {'天/日均':<10} | "
                f"{'T+0':>7} | {'T+0超额':>8} | {'总盈亏':>7} | "
                f"{'日超额胜':>7} | {'冲高>1%':>7}"
            )
            print(hdr)
            print("-" * 92)
            for label, pnl in variants:
                res = _run_on_panel(enr, pnl, strat, args.days)
                for win_name, key in (("全样", "d232"), ("前半", "is"), ("后半", "oos")):
                    s = res[key]
                    cnt = f"{s['days']}d/{s['per_day']}"
                    dw = f"{s['day_ex_win']}%" if s["day_ex_win"] is not None else "-"
                    m1 = f"{s['max_t1_1pct']}%" if s["max_t1_1pct"] is not None else "-"
                    print(
                        f"{label:<22} | {win_name:<4} | {cnt:<10} | "
                        f"{_fmt(s['t0']):>7} | {_fmt(s['t0_ex']):>8} | "
                        f"{_fmt(s['tot']):>7} | {dw:>7} | {m1:>7}",
                    )


if __name__ == "__main__":
    main()
