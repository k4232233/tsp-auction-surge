# 核心算法、盘前信号、评分模型与回测口径说明

> **文档目的**：面向策略研发、量化复核与系统维护人员，精确记录当前实现（v1.2.0）中的字段口径、数学公式、截面统计、13 项非互斥盘前信号、`alpha_score` 综合评分、策略引擎、T+0/T+1 盈亏及 Polars 本地历史回测逻辑。所有公式、阈值、边界与舍入方式均以源码直接核验为准。

---

## 1. 字段体系与数值口径

**当前实现**（`backend/fields.py` L16–152）：字段元数据表（`ALL_FIELDS`）共注册 **63 个可筛选/导出字段**（6 个文本字段 + 57 个数值字段），运行时每条出票记录还会额外附加 `signals`（徽章对象列表）、`rank`、`t0`、`t1`、`total` 等非注册展示字段。注册字段按来源分为四类：

| 分类 | 数量 | 持久化位置 | 说明 |
|---|---:|---|---|
| `SNAPSHOT_FIELDS`（快照原始字段） | 15 | `snapshots/<date>.parquet` | fuyao 接口原样入库，非有限值（`NaN`/`Inf`/`None`/`bool`）统一转为 `None` |
| `DERIVED_FIELDS`（派生字段） | 1 | `snapshots/<date>.parquet` | `unmatched_amount`（未匹配金额） |
| `BASELINE_FIELDS`（9:20 基线演变） | 4 | `snapshots/<date>.parquet` | `auction_pct_920`、`auction_amount_920`、`auction_delta_pct`、`auction_amt_mult` |
| `ENRICHED_FIELDS`（本地增强字段） | 43 | 不落盘快照 Parquet；**随正式出票写入 `picks/<date>.json`** | 全市场 9:25 情绪门控（`mkt_red_ratio`、`prev_lu_open_prem`）、同花顺行业/概念双轨截面（含 V2 收缩中位/广度/涨停共振 12 字段）、历史日 K 形态与龙头动量/触板（含 `ret_10d`、`ma5_ma20_spread`、`touch_lu_10d`）、`calc_vol_ratio`、`alpha_score`、`signal_tags` |

### 1.1 全量 63 字段与前端展示列速查表

> 说明：前端表格固定显示左侧「`#`」「`标的`（名称 + 板块标 + 代码 + 信号徽章）」与右侧「`T+0` / `T+1` / `总盈亏`」；中间提供 **38 个可开关列**（其中 **9 列默认展示**，持久化键 `tsp-as-visible-cols-v4`），其余字段用于策略筛选、排序、悬停提示或 CSV 导出（`backend/fields.py`、`frontend/src/Page.tsx`）。

| 字段名 | 前端列名（展示状态） | 含义 | 来源 | 存储 / 输入单位 |
|---|---|---|---|---|
| `thscode` | 标的（固定列） | 同花顺标准证券代码（如 `000001.SZ`） | fuyao 上游直返 | 文本 / 文本 |
| `ticker` | —（仅策略/CSV） | 6 位纯数字证券代码（缺失时由 `thscode` 截取） | fuyao 上游直返 | 文本 / 文本 |
| `name` | 标的（固定列） | 证券简称 | fuyao 上游直返 | 文本 / 文本 |
| `auction_price` | 竞价价（可选隐藏） | 9:25 集合竞价成交价 | fuyao 上游直返 | 元 / 元 |
| `auction_pct` | **竞价涨幅（默认）** | 集合竞价涨跌幅，`(竞价价 / 昨收 - 1) × 100` | fuyao 上游直返 | `%` / `%` |
| `auction_volume` | —（仅策略/CSV） | 集合竞价成交量（1 手 = 100 股；`竞价量 × 100 × 竞价价 = 竞价额`） | fuyao 上游直返 | 手 / 手 |
| `auction_amount` | **竞价额（默认）** | 集合竞价成交金额 | fuyao 上游直返 | 元 / **万元**（`×10000`） |
| `auction_unmatched` | 未匹配量（可选隐藏） | 9:25 结束时未匹配委托量；正数买盘、负数卖盘（**代码推断**，待 fuyao 文档确认） | fuyao 上游直返 | 手 / 手 |
| `auction_turnover_pct` | 竞价换手（可选隐藏） | 集合竞价换手率，`竞价量(股) / 流通股本 × 100` | fuyao 上游直返 | `%` / `%` |
| `auction_yesterday_ratio_pct` | 昨比（可选隐藏） | 竞价量占昨日全天成交量比例，`竞价量 / 昨日全天成交量 × 100` | fuyao 上游直返 | `%` / `%` |
| `auction_volume_ratio` | 接口量比（可选隐藏） | fuyao 接口原样返回的量比（实测常见为 `0`，推荐改看 `竞价量比`） | fuyao 上游直返 | 无量纲 / 无量纲 |
| `pre_close_price` | —（仅策略/CSV） | 前一交易日收盘价（除权日为除权参考昨收） | fuyao 上游直返 | 元 / 元 |
| `open_price` | —（仅策略/CSV） | 当日开盘价（A 股 9:25 竞价终态下等于竞价价） | fuyao 上游直返 | 元 / 元 |
| `last_price` | —（仅策略/CSV） | 最新成交价（09:30 开盘后手动扫描时为盘中最新价） | fuyao 上游直返 | 元 / 元 |
| `float_market_cap` | 流通市值（可选隐藏） | 按最新价动态计算的流通市值（09:30 后盘中会变） | fuyao 上游直返 | 元 / 条件**万元**；基础过滤**亿** |
| `unmatched_amount` | **未匹配额（默认）** | 未匹配委托金额，`auction_unmatched × 100 × auction_price`（红买绿卖） | 本扩展派生（基于 fuyao） | 元 / **万元**（`×10000`） |
| `auction_pct_920` | —（仅策略/CSV） | 09:20:10 不可撤单初始阶段竞价涨幅 | fuyao 9:20 `stage=live` | `%` / `%` |
| `auction_amount_920` | —（仅策略/CSV） | 09:20:10 不可撤单初始阶段竞价额 | fuyao 9:20 `stage=live` | 元 / **万元**（`×10000`） |
| `auction_delta_pct` | **9:20→9:25（默认）** | 不可撤单阶段竞价涨幅演变，`auction_pct - auction_pct_920`（悬停看放量倍数） | 本扩展计算（9:20 vs 9:25） | `%` / `%` |
| `auction_amt_mult` | 9:20→9:25 悬停提示 | 尾盘竞价放量倍数，`auction_amount / auction_amount_920` | 本扩展计算（9:20 vs 9:25） | 倍 / 倍 |
| `mkt_red_ratio` | 大盘红盘率（可选隐藏） | 当日 9:25 全市场有效股 `auction_pct > 0` 占比（全局同值，供右侧策略情绪门控） | 本扩展截面计算 | `%` / `%` |
| `prev_lu_open_prem` | 昨板今溢价（可选隐藏） | 昨日涨停股在今日 9:25 的平均竞价涨幅（全局同值，OHLC 封板口径兜底） | 本扩展截面计算（fuyao + 日 K） | `%` / `%` |
| `industry` | 所属行业（可选隐藏） | 同花顺所属行业（表格展示一级名，悬停看全称） | TSP 本地 `ext_hy_ths` | 文本 / 文本 |
| `ind_open_avg` | —（仅策略/CSV） | 所属行业 9:25 有效股截尾（`±5%`）竞价涨幅均值 | 本扩展截面计算 | `%` / `%` |
| `ind_open_median` | 行业收缩中位（可选隐藏） | 所属行业小样本贝叶斯收缩后的标准中位数竞价涨幅（$k=8$） | 本扩展 V2 截面计算 | `%` / `%` |
| `ind_rel_open` | 行业强弱（可选隐藏） | 所属行业相对大盘强弱，`ind_open_avg - mkt_clip_avg` | 本扩展截面计算 | `%` / `%` |
| `rel_ind_open` | 相对行业（可选隐藏） | 个股相对所属行业折溢价，`auction_pct - ind_open_avg`（负为折价） | 本扩展截面计算 | `%` / `%` |
| `ind_rel_median` | 行业中位强弱（可选隐藏） | 所属行业 V2 收缩中位相对大盘中位，`ind_open_median - mkt_median` | 本扩展 V2 截面计算 | `%` / `%` |
| `rel_ind_median` | 相对行业中位（可选隐藏） | 个股相对所属行业 V2 收缩中位折溢价，`auction_pct - ind_open_median` | 本扩展 V2 截面计算 | `%` / `%` |
| `ind_strong_n` | —（仅策略/CSV） | 所属行业内 9:25 高开 `≥ 1.5%` 的有效股家数 | 本扩展截面计算 | 只 / 只 |
| `ind_red_ratio` | 行业红盘率（可选隐藏） | 所属行业内 `auction_pct > 0` 有效股占比 | 本扩展 V2 截面计算 | `%` / `%` |
| `ind_strong_ratio` | 行业强势率（可选隐藏） | 所属行业内 `auction_pct >= 1.5%` 有效股占比 | 本扩展 V2 截面计算 | `%` / `%` |
| `ind_near_limit_ratio` | 行业涨停共振（可选隐藏） | 所属行业内接近涨停（`>= 0.8 × 板块涨停幅度`）有效股占比 | 本扩展 V2 截面计算 | `%` / `%` |
| `top_concept` | **领涨概念（默认）** | 清洗后（8~150 只成分股、去宽基噪声）当日综合热度 `heat_g` 最强的细分概念（无则回退行业） | 本扩展截面计算（`ext_gn_ths`） | 文本 / 文本 |
| `concept_open_avg` | —（仅策略/CSV） | 领涨概念 9:25 有效股截尾（`±5%`）竞价涨幅均值 | 本扩展截面计算 | `%` / `%` |
| `concept_open_median` | 概念收缩中位（可选隐藏） | 领涨概念小样本贝叶斯收缩后的标准中位数竞价涨幅（$k=8$） | 本扩展 V2 截面计算 | `%` / `%` |
| `concept_rel_open` | 概念强弱（可选隐藏） | 领涨概念相对大盘强弱，`concept_open_avg - mkt_clip_avg` | 本扩展截面计算 | `%` / `%` |
| `rel_concept_open` | **相对概念（默认）** | 个股相对领涨概念折溢价，`auction_pct - concept_open_avg`（负为折价） | 本扩展截面计算 | `%` / `%` |
| `concept_rel_median` | 概念中位强弱（可选隐藏） | 领涨概念 V2 收缩中位相对大盘中位，`concept_open_median - mkt_median` | 本扩展 V2 截面计算 | `%` / `%` |
| `rel_concept_median` | 相对概念中位（可选隐藏） | 个股相对领涨概念 V2 收缩中位折溢价，`auction_pct - concept_open_median` | 本扩展 V2 截面计算 | `%` / `%` |
| `concept_mean_rel_open` | 概念综合（可选隐藏） | 个股全部有效细分概念相对大盘强弱的算术均值 | 本扩展截面计算 | `%` / `%` |
| `concept_strong_n` | —（仅策略/CSV） | 领涨概念内 9:25 高开 `≥ 1.5%` 的有效股家数 | 本扩展截面计算 | 只 / 只 |
| `concept_red_ratio` | 概念红盘率（可选隐藏） | 领涨概念内 `auction_pct > 0` 有效股占比 | 本扩展 V2 截面计算 | `%` / `%` |
| `concept_strong_ratio` | 概念强势率（可选隐藏） | 领涨概念内 `auction_pct >= 1.5%` 有效股占比 | 本扩展 V2 截面计算 | `%` / `%` |
| `concept_near_limit_ratio` | 概念涨停共振（可选隐藏） | 领涨概念内接近涨停（`>= 0.8 × 板块涨停幅度`）有效股占比 | 本扩展 V2 截面计算 | `%` / `%` |
| `prev_pct` | **昨涨 / 板（默认）** | 前一交易日涨跌幅（与 `prev_limit_ups` 合并展示） | 本扩展计算（`kline_daily_enriched`） | `%` / `%` |
| `ret_3d` | —（仅策略/CSV） | 截至昨日的近 3 日累计涨幅 | 本扩展计算（`kline_daily_enriched`） | `%` / `%` |
| `ret_5d` | —（仅策略/CSV） | 截至昨日的近 5 日累计涨幅 | 本扩展计算（`kline_daily_enriched`） | `%` / `%` |
| `ret_10d` | 10日涨幅（可选隐藏） | 截至昨日的近 10 日累计涨幅 | 本扩展计算（`kline_daily_enriched`） | `%` / `%` |
| `ret_20d` | —（仅策略/CSV） | 截至昨日的近 20 日累计涨幅 | 本扩展计算（`kline_daily_enriched`） | `%` / `%` |
| `ma20_bias` | —（仅策略/CSV） | 昨日收盘价相对 20 日均线偏离度 | 本扩展计算（`kline_daily_enriched`） | `%` / `%` |
| `ma5_ma20_spread` | MA5/20差（可选隐藏） | `(昨MA5 / 昨MA20 - 1) × 100`，`> 0` 即 `MA5 > MA20` 多头排列 | 本扩展计算（`kline_daily_enriched`） | `%` / `%` |
| `prev_turnover` | 昨换手（可选隐藏） | 昨日换手率 | TSP 本地 `kline_daily_enriched` | `%` / `%` |
| `prev_amp` | —（仅策略/CSV） | 昨日振幅，`((昨高 - 昨低) / 昨收) × 100` | 本扩展计算（`kline_daily_enriched`） | `%` / `%` |
| `prev_close_pos` | —（仅策略/CSV） | 昨日收盘在全天高低区间的位置，`(昨收 - 昨低) / (昨高 - 昨低)` | 本扩展计算（`kline_daily_enriched`） | 无量纲（`0~1`） |
| `prev_amount` | —（仅策略/CSV） | 昨日全天成交额 | TSP 本地 `kline_daily_enriched` | 元 / **万元**（`×10000`） |
| `prev_limit_ups` | **昨涨 / 板（合并徽章）** | 昨日连续涨停板数（`>0` 时在「昨涨 / 板」旁显示 `N板`） | TSP 本地 `kline_daily_enriched` | 板 / 板 |
| `prev2_limit_ups` | —（仅策略/CSV） | 前一交易日之前一日（T-2）连续涨停板数 | TSP 本地 `kline_daily_enriched` | 板 / 板 |
| `touch_lu_10d` | 10日触板（可选隐藏） | 近 10 个交易日内盘中最高价触及或封住涨停板次数（主板 `≥9.5%`、双创 `≥19.5%`，OHLC 独立计算防空值） | 本扩展计算（`kline_daily_enriched`） | 次 / 次 |
| `lu_20d` | —（仅策略/CSV） | 截至昨日的近 20 日涨停次数累计 | 本扩展计算（`kline_daily_enriched`） | 次 / 次 |
| `calc_vol_ratio` | **竞价量比（默认）** | `auction_volume × 240 / 前5有效日均量`（前端展示 `Nx`，`≥10x` 高亮） | 本扩展计算（fuyao + 日 K） | 倍 / 倍 |
| `alpha_score` | **综合分（默认）** | 行业+概念双共振、折溢价、筹码、流动性与盘口承接启发式评分（`10~98`，前端取整） | 本扩展评分模型 | 分 / 分 |
| `signal_tags` | 标的列徽章（固定展示） | 命中的 13 项盘前信号逗号串（表格行内风控置顶，最多直接显示 3 个并折叠 `+N`） | 本扩展 13 项信号规则 | 文本 / 文本 |

> **测试覆盖**：`tests/test_auction_surge.py` — `test_units_match_real_fuyao_sample`、`test_field_meta_money_inputs_in_wan_prices_unscaled`；`frontend/src/StrategyEditor.test.ts` — `shows money conditions in 万元 and stores them in 元`。

---

## 2. 9:20→9:25 演变、历史日 K 特征与竞价量比

### 2.1 9:20→9:25 不可撤单阶段演变

**当前实现**（`backend/enrich.py` L539–557）：

- **合并规则**：仅当行内 `auction_pct_920 is None` 时，才从当日内存 `baseline_920` 取值，且触发后 `auction_pct_920` 与 `auction_amount_920` **两个字段一起整体替换**（`enrich.py` L539–542）；行内已有 `auction_pct_920`（如历史已落盘 Parquet）时保留行内值。
- **竞价演变（`auction_delta_pct`，单位 `%`）**：
  $$\text{auction\_delta\_pct} = \text{round}(\text{auction\_pct} - \text{auction\_pct\_920},\ 2)$$
  注意写回行内的 `auction_pct_920` 会保留 2 位小数，但计算差值时使用的是**舍入前**的原始 `auction_pct_920` 再做 `round(..., 2)`（L545–548）。当 `auction_pct_920` 或 `auction_pct` 为空时，尝试沿用行内既有 `auction_delta_pct`（保留 2 位小数），否则为 `None`。
- **尾盘放量倍数（`auction_amt_mult`，单位 `倍`）**：
  $$\text{auction\_amt\_mult} = \text{round}\left(\frac{\text{auction\_amount}}{\text{auction\_amount\_920}},\ 2\right)$$
  要求 `auction_amount_920 > 0` 且 `auction_amount > 0`；否则尝试沿用行内既有值，再否则为 `None`。

### 2.2 历史日 K 特征（零未来函数约束）

**当前实现**（`backend/enrich.py` L399–501）：

- 数据来源：`kline_daily_enriched/date=YYYY-MM-DD/*.parquet`，严格过滤 `date < target_date`（`L404`），仅读取最近 **`_HISTORY_LOOKBACK_DAYS = 25`** 个本地日 K 日期分区（`date=` 目录，不对照交易日历；本地数据有缺口时实际自然跨度大于 25 个交易日，`L30, L407`）。价格复权口径**直接以 TSP 本地存储数据是否复权为准**，本扩展不额外做二次复权处理。
- 聚合到每个标的在 `target_date` 之前最近一个有数据的交易日（记其收盘/最高/最低为 $C_0, H_0, L_0$，前推 $k$ 条记录收盘为 $C_{-k}$）：

| 字段 | 数学公式 | 单位/精度 | 边界与空值处理 | 源码位置 |
|---|---|---|---|---|
| `prev_pct` | $(C_0 / C_{-1} - 1) \times 100$ | `%`，`round(..., 2)` | $C_0$ 或 $C_{-1}$ 非正/缺失时 `None` | `enrich.py` L436, L469–475 |
| `ret_3d` | $(C_0 / C_{-3} - 1) \times 100$ | `%`，`round(..., 2)` | 同上 | `enrich.py` L437, L476 |
| `ret_5d` | $(C_0 / C_{-5} - 1) \times 100$ | `%`，`round(..., 2)` | 同上 | `enrich.py` `load_kline_features` |
| `ret_10d` | $(C_0 / C_{-10} - 1) \times 100$ | `%`，`round(..., 2)` | 同上 | `enrich.py` `load_kline_features` |
| `ret_20d` | $(C_0 / C_{-20} - 1) \times 100$ | `%`，`round(..., 2)` | 同上 | `enrich.py` `load_kline_features` |
| `ma20_bias` | $(C_0 / \text{MA20} - 1) \times 100$ | `%`，`round(..., 2)` | `MA20` 使用 `rolling_mean(20, min_samples=5)` | `enrich.py` `load_kline_features` |
| `ma5_ma20_spread` | $(\text{MA5} / \text{MA20} - 1) \times 100$ | `%`，`round(..., 2)` | `MA5` 使用 `rolling_mean(5, min_samples=5)`，`> 0` 即 `MA5 > MA20` 多头排列 | `enrich.py` `load_kline_features` |
| `prev_turnover` | `turnover_rate` | `%`，`round(..., 2)` | 缺失为 `None` | `enrich.py` L480 |
| `prev_amp` | $((H_0 - L_0) / C_0) \times 100$ | `%`，`round(..., 2)` | 注意分母为昨日收盘价 $C_0$（非前日收盘）；$C_0 \le 0$ 时 `None` | `enrich.py` L481–485 |
| `prev_close_pos` | $(C_0 - L_0) / (H_0 - L_0)$ | `[0, 1]`，`round(..., 3)` | 当 $H_0 \le L_0$（如一字板）或价格缺失时**默认 `0.5`** | `enrich.py` L463–467, L486 |
| `prev_amount` | `amount` | 元（原值不舍入） | 缺失为 `None` | `enrich.py` L487 |
| `prev_limit_ups` | `consecutive_limit_ups` | 板（整数转 float） | 缺失按 `0.0` | `enrich.py` L488 |
| `prev2_limit_ups` | `shift(1)` 后的 `consecutive_limit_ups` | 板（整数转 float） | 缺失按 `0.0` | `enrich.py` `load_kline_features` |
| `touch_lu_10d` | 近 10 日内日内最高价触及涨停（$(H_t / C_{t-1} - 1) \ge L_{\text{ratio}}$）的次数 | 次（整数转 float） | 由 OHLC 直接计算（主板 `0.095`、双创 `0.195`、北交 `0.295`），`rolling_sum(10, min_samples=1)`，缺失按 `0.0` | `enrich.py` `load_kline_features` |
| `lu_20d` | 近 20 日内 `consecutive_limit_ups >= 1` 的天数累计 | 次（整数转 float） | `rolling_sum(20, min_samples=1)`，缺失按 `0.0` | `enrich.py` `load_kline_features` |

### 2.3 竞价量比（`calc_vol_ratio`）

**当前实现**（`backend/enrich.py` L427–432, L567–574；日 K `volume` 单位为手及与 TSP 全市场竞价扫描 `auction_vol_ratio` 同口径系**代码注释声明**，未在 TSP 宿主侧单独核验）：

1. **基线均量（`vol_ma5`）**：在 `date < target_date` 的近 25 个本地日 K 分区窗口内，**仅筛选 `volume > 0` 且非空的交易日**，按标的取最近最多 5 个有效交易日的 `volume` 均值（按注释口径单位为手）。停牌零成交日不计入分母。
2. **公式**：
   $$\text{calc\_vol\_ratio} = \text{round}\left(\frac{\text{auction\_volume} \times 240.0}{\text{vol\_ma5}},\ 2\right)$$
   其中 `240.0` 为 A 股每日 240 分钟连续交易时长折算系数。
3. **边界**：当 `auction_volume` 为空或 `<= 0`，或 `vol_ma5` 为空或 `<= 0` 时，结果为 `None`（前端展示 `-`；非空时展示 `${v.toFixed(1)}x`，`>= 10` 高亮显示，`Page.tsx` L713–720）。
4. **可复算示意案例**（示意数据）：
   - 某标的近 6 个交易日成交量（手）为 `[90000, 110000, 0(停牌), 80000, 120000, 100000]`。
   - 剔除 `0` 后取最后 5 个有效交易日：`vol_ma5 = (90000 + 110000 + 80000 + 120000 + 100000) / 5 = 100000.0` 手。
   - 当日 `auction_volume = 3500` 手 → `calc_vol_ratio = round(3500 * 240.0 / 100000.0, 2) = 8.4`（前端显示 `8.4x`）。

---

## 3. 行业 + 概念双轨共振与截面统计

**当前实现**（`backend/enrich.py` L31–39, L70–87, L301–375, L582–733）：

### 3.1 概念噪声清洗规则

读取 `ext_data/ext_gn_ths/part.parquet`，按 `;` 或 `；` 拆分单股概念并去重后，仅保留同时满足以下条件的概念标签：
1. **成分股规模**：全市场归属该概念的股票数处于 **`[8, 150]`** 闭区间（`_CONCEPT_MIN_SIZE = 8`，`_CONCEPT_MAX_SIZE = 150`）。
2. **剔除宽基/风格/事件噪声关键词**：概念名称不包含以下 26 个子串之一：
   `融券`、`股通`、`MSCI`、`标普`、`富时`、`同花顺`、`百元`、`高股息`、`证金`、`汇金`、`社保`、`QFII`、`中字头`、`央企`、`国企改革`、`专精特新`、`小盘`、`大盘`、`微盘`、`昨日`、`连板`、`涨停`、`新股`、`次新`、`重组`、`股权转让`，且不匹配 `ST` 词边界正则 `(?:^|[^A-Za-z])ST(?![A-Za-z])`（避免误删 `BEST芯片`、`MSTAR` 等正常概念）。
3. **当日有效样本门槛**：在当日 9:25 截面中，该概念至少有 **`5` 只**（`_CONCEPT_MIN_ACTIVE = 5`）有效普通股参与统计才纳入 `gn_stats`。
4. **轻量历史归档（防重算漂移）**：每次预热或扫描读取 `ext_hy_ths` / `ext_gn_ths` 时，按 SHA256 内容去重归档至 `<ext_root>/taxonomy/{hy,gn}_<date>.parquet`（仅当 `target_date >= 最新归档日` 且内容变更时写入）；历史日期重算优先读取 `<= target_date` 最近归档，早于首次归档时回退 TSP 当前表（`store.py` `archive_taxonomy_file` / `resolve_taxonomy_file`）。

### 3.2 截面有效股范围与截尾均值（`±5%`）

参与全市场、行业、概念 9:25 截面统计的有效股票必须同时满足（`enrich.py` L584–590）：
- `auction_pct` 非空、`auction_price > 0`、`auction_volume > 0`；
- 名称不含 `ST`（忽略大小写）；
- 不属于北交所（`enrich.py::_is_bj` L70–73 仅排除 `.BJ` 及 `4/8/92` 开头；**注意：截面统计包含沪深主板 + 双创板（创业板 `30x`、科创板 `688/689`），而策略基础过滤 `exclude_star_bj` 默认在出票阶段同时排除双创板与北交所**）。

对每只有效股计算截尾竞价涨幅：
$$\text{ap\_clip} = \max(-5.0,\ \min(5.0,\ \text{auction\_pct}))$$

- **全市场统计**：
  - `mkt_clip_avg`：全部有效股 `ap_clip` 的算术均值（用于 V1 行业/概念相对大盘强弱）。
  - `summary.avg_pct`：全部有效股未截尾 `auction_pct` 均值（保留 2 位小数）。
  - `summary.med_pct`：全部有效股未截尾 `auction_pct` 的**标准中位数**（偶数样本取中间两数平均；保留 2 位小数）。
  - `summary.red_ratio`：`round(count(auction_pct > 0) / total * 100.0, 1)`（红盘率，`%`；同步回填至每行 `mkt_red_ratio`）。
  - `summary.strong_ratio`：`round(count(auction_pct >= 1.5) / total * 100.0, 1)`（强势率，`%`）。
  - `summary.prev_lu_open_prem`：昨日封涨停个股（由日 K OHLC 封板或 `prev_limit_ups >= 1` 判定）今日 9:25 `auction_pct` 算术均值（2 位小数；同步回填至每行 `prev_lu_open_prem`）。
- **行业与概念多维截面统计（V1 截尾 + V2 多维强度并行）**：
  - `ind_stats` 对所有含至少 1 只有效股的行业均计算（领涨行业 Top 3 要求 `>= 5` 只）；概念统一要求当日有效股 `>= 5` 只。
  - **V1 兼容字段**（保留 2 位小数）：`ind_open_avg` / `concept_open_avg`（`ap_clip` 均值）、`ind_rel_open` / `concept_rel_open`（相对 `mkt_clip_avg`）、`rel_ind_open` / `rel_concept_open`（个股未截尾 `auction_pct` 减板块截尾均值）、`concept_mean_rel_open`（命中概念 `clip_rel` 均值）、`ind_strong_n` / `concept_strong_n`（`auction_pct >= 1.5` 家数）。
  - **V2 多维强度字段**（`enrich.py::_sector_stats`，收缩系数 `_SHRINK_K = 8.0`）：
    - 样本可靠性权重 $w_g = \frac{n}{n + 8}$，**收缩中位数** `ind_open_median` / `concept_open_median` = $w_g \cdot \text{median}(x) + (1 - w_g) \cdot \text{mkt\_med}$（2 位小数）；
    - **中位相对强弱与折溢价**：`ind_rel_median` / `concept_rel_median` = 收缩中位数 − `mkt_med`，`rel_ind_median` / `rel_concept_median` = 个股 `auction_pct` − 板块收缩中位数（2 位小数）；
    - **红盘率** `ind_red_ratio` / `concept_red_ratio` = $N(x > 0) / n \times 100$（1 位小数）；
    - **强势率** `ind_strong_ratio` / `concept_strong_ratio` = $N(x \ge 1.5) / n \times 100$（1 位小数）；
    - **涨停共振** `ind_near_limit_ratio` / `concept_near_limit_ratio` = $N(x \ge 0.8 \times L_i) / n \times 100$（1 位小数；$L_i$ 按板块近似：ST `5%`、主板 `10%`、双创 `20%`、北交 `30%`）；
    - **统一收缩综合热度**（用于选个股 `top_concept` 与领涨行业/概念 Top 3 排序）：
      $$\text{heat}_g = M_{g,\text{adj}} + w_g \times \Big(0.02 \times \text{strong\_ratio}_g + \mathbb{I}(\text{near\_limit\_n}_g \ge 2) \times 0.05 \times \text{near\_limit\_ratio}_g\Big)$$
      并列时依次按 `strong_ratio` → `red_ratio` → `near_limit_ratio` 降序、**名称字典序升序**决胜（实盘与回测完全一致）。
- **回填范围与领涨 Top 3**：
  - 截面回填、13 项信号及 `alpha_score` 计算循环遍历**全市场所有行**（包括未参与截面统计的 ST、北交所与零成交标的）。
  - 领涨行业/概念 Top 3 按 `heat_g` 排序，输出含 `raw_avg`（真实原始均值）、`median`（收缩中位）、`med_raw`、`red_ratio`、`strong_ratio`、`near_limit_n`、`near_limit_ratio`、`heat` 等完整多维指标（前端芯片优先展示 `raw_avg` 并于悬停提示展示多维详情）。领涨行业按行业全名分组，展示名取一级名 `split("-", 1)[0]`。

---

## 4. 13 项非互斥盘前信号规则

**当前实现**（`backend/enrich.py` `SIGNAL_ORDER` 与 `compute_signals`）：

所有 13 项规则（**7 机会 + 6 风控**）**独立判定、互不互斥（all-match）**；当 `auction_pct` 为 `None` 时直接返回空列表。结果写入 `row["signals"]`（对象列表）及 `row["signal_tags"]`（逗号拼接字符串）。前端表格展示时将 `kind="risk"` 排在前面，最多直接显示 3 个，其余折叠为 `+N`。全市场情绪条中 `market_summary.signals` 仅统计 `auction_pct` 非空、`auction_volume > 0`、非 ST、非北交所的股票（含沪深主板与双创）。

先定义公共布尔变量：`is_s2w = (auction_delta_pct is not None) and (auction_delta_pct <= -1.0)`。

| 序号 | 信号名称 | 类别 (`kind`/`tone`) | 触发条件（除显式标注 `∨` 的括号分组外均为 AND；`a <= x <= b` 为闭区间，`<`/`>` 为开区间） | 缺失值行为 |
|---:|---|---|---|---|
| 1 | **首板弱转强** | `opp` / `pink` | `prev_limit_ups == 1` ∧ `0.0 <= auction_pct <= 5.5` ∧ `2.0 <= prev_turnover <= 18.0` ∧ (`ret_20d is None` ∨ `ret_20d < 35.0`) ∧ `not is_s2w` | `prev_turnover` 缺失则不触发；`ret_20d` 或 9:20 基线缺失时允许触发 |
| 2 | **连板加速** | `opp` / `pink` | `prev_limit_ups >= 2` ∧ `1.0 <= auction_pct <= 7.5` ∧ (`auction_unmatched is None` ∨ `auction_unmatched > 0`) ∧ `not is_s2w` | `auction_unmatched` 或 9:20 基线缺失时允许触发 |
| 3 | **断板反包** | `opp` / `violet` | `prev2_limit_ups >= 1` ∧ `prev_limit_ups == 0` ∧ `-6.0 <= prev_pct <= 2.0` ∧ `auction_pct >= 0.5` ∧ `not is_s2w` | `prev_pct` 缺失则不触发 |
| 4 | **竞价弱转强** | `opp` / `cyan` | `auction_delta_pct >= 1.0` ∧ `auction_amt_mult >= 1.5` ∧ `auction_pct >= -1.0` | **必须有 9:20 基线**（`delta` 与 `mult` 均非空） |
| 5 | **大单抢筹** | `opp` / `cyan` | `unmatched_amount >= 5_000_000` ∧ `auction_amount >= 3_000_000` ∧ `-1.0 <= auction_pct < 8.5` ∧ `not is_s2w` | 纯 9:25 盘口信号；缺未匹配额/竞价额不触发，`< 8.5%` 排除一字板 |
| 6 | **放量点火** | `opp` / `violet` | `calc_vol_ratio >= 10.0` ∧ `auction_amount >= 5_000_000` ∧ `0.0 <= auction_pct < 8.5` ∧ `not is_s2w` | 纯 9:25 盘口信号；要求竞价额 ≥ 500 万滤除小额毛刺量比 |
| 7 | **强势补涨** | `opp` / `mint` | (`ind_rel_open >= 0.3` ∧ `rel_ind_open <= -1.0`) ∨ (`concept_rel_open >= 0.3` ∧ `rel_concept_open <= -1.0`)，且 `-3.5 <= auction_pct <= 0.5` ∧ `prev_turnover <= 6.0` ∧ `prev_amp <= 6.0` | 行业与概念至少一条达标；`prev_turnover`、`prev_amp` 不可缺 |
| 8 | **竞价强转弱** | `risk` / `danger` | `auction_delta_pct <= -1.0`（即 `is_s2w`） | 无 9:20 基线时不触发 |
| 9 | **大单压盘** | `risk` / `danger` | `unmatched_amount <= -5_000_000` | 纯 9:25 盘口风控；未匹配额缺失不触发 |
| 10 | **核按钮风险** | `risk` / `danger` | (`prev_limit_ups >= 1` ∨ `prev_pct >= 5.0`) ∧ (`auction_pct <= -4.0` ∨ (`auction_pct <= -2.0` ∧ `unmatched_amount <= -5_000_000`)) | 昨日涨停或大涨 ≥5%，且今日大幅低开或大额卖盘未匹配 |
| 11 | **高位破位** | `risk` / `warn` | `ret_20d >= 25.0` ∧ `ma20_bias <= 0.0` | 两者均须非空（实盘与回测均生效） |
| 12 | **追高警示** | `risk` / `warn` | `auction_pct >= 5.0` ∨ (`ret_20d is not None` ∧ `ret_20d >= 40.0`) | 仅需满足任一条件（实盘与回测均生效） |
| 13 | **爆量分歧** | `risk` / `warn` | `prev_turnover >= 15.0` ∧ `prev_amp >= 10.0` | 两者均须非空（实盘与回测均生效） |

---

## 5. `alpha_score` 综合评分模型

**当前实现**（`backend/enrich.py` L213–284）：

- **性质说明**：`alpha_score` 是**启发式多因子加权综合评分**（基准分 `50.0`，最终限幅至 `[10.0, 98.0]` 并保留 1 位小数 `round(..., 1)`），用于盘前相对排序与筛选，**不代表真实的上涨概率或校准胜率**。前端表格列渲染时通过 `Math.round(sc)` 显示整数，`>= 65` 高亮（`Page.tsx` L612–614）。

### 5.1 评分因子明细表

| 序号 | 因子分组 | 输入字段 | 计算逻辑与分支优先级 | 单项限幅/加减分 | 缺失处理 | 源码行号 |
|---:|---|---|---|---|---|---|
| 0 | **基准分** | 无 | 固定起始分 | `50.0` | — | `enrich.py` L215 |
| 1a | **板块强度（有细分概念）** | `concept_mean_rel_open` (`m`), `concept_rel_open` (`c`), `ind_rel_open` (`i`) | 先算 `gn_sig`：若 `m` 与 `c` 均非空则 `0.6*m + 0.4*c`，否则取非空者。当 `gn_sig` 非空时：<br>① 概念分 `gn_sig * 10.0`<br>② 若 `i` 非空，加行业分 `i * 8.0`<br>③ 若 `i >= 0.2` 且 `c >= 0.25`，加**双共振奖励** | ① `[-8.0, +12.0]`<br>② `[-8.0, +10.0]`<br>③ `+4.0` | 仅概念有效、行业缺失时只加① | `enrich.py` L229–239 |
| 1b | **板块强度（无细分概念回退）** | `ind_rel_open` (`i`) | 当 `gn_sig is None` 且 `i` 非空时：`i * 12.0` | `[-12.0, +16.0]` | 两者皆缺时 `+0` | `enrich.py` L240–241 |
| 2 | **相对板块折溢价** | `rel_ind_open` (`ri`), `rel_concept_open` (`rc`), `auction_pct` (`ap`) | 优先级从高到低（互斥分支）：<br>① `ri` 与 `rc` 均非空：`rel_blend = 0.55*ri + 0.45*rc`，加 `-rel_blend * 5.5`<br>② 仅 `ri` 非空：加 `-ri * 5.5`<br>③ 仅 `rc` 非空：加 `-rc * 5.5`<br>④ 均空但 `ap` 非空：加 `-ap * 2.5` | ①②③ `[-16.0, +18.0]`<br>④ `[-12.0, +10.0]` | 折价（负值）加分，溢价抢跑（正值）扣分；全缺 `+0` | `enrich.py` L244–254 |
| 3 | **筹码稳定度** | `prev_turnover`, `prev_amp` | ① `(6.0 - prev_turnover) * 1.1`<br>② `(6.0 - prev_amp) * 1.0` | ① `[-12.0, +8.0]`<br>② `[-10.0, +6.0]` | 缺失项 `+0` | `enrich.py` L257–260 |
| 4 | **流动性保护** | `auction_amount`（元） | `< 500,000` → `-8.0`；`< 1,000,000` → `-4.0`；`>= 3,000,000` → `+2.0`；`[100万, 300万)` → `0` | `{-8.0, -4.0, 0, +2.0}` | 缺失 `+0` | `enrich.py` L263–269 |
| 5a | **盘口未匹配承接** | `unmatched_amount`（元） | `> 0` → `+4.0`；`< 0` → `-3.0`；`== 0` → `0` | `{-3.0, 0, +4.0}` | 缺失 `+0` | `enrich.py` L272–276 |
| 5b | **9:20→9:25 演变** | `auction_delta_pct` (`d`), `auction_amt_mult` (`m`) | `d <= -1.0` → `-14.0`；否则若 `d >= 1.0` 且 (`m is None` ∨ `m >= 1.5`) → `+8.0` | `{-14.0, 0, +8.0}` | `d` 缺失 `+0` | `enrich.py` L277–281 |
| 5c | **风控信号惩罚** | `signals` | 命中任意 `kind == "risk"` 信号（1 项或多项均只扣一次） | `-6.0` | 未命中 `+0` | `enrich.py` L282–283 |
| 6 | **最终限幅与舍入** | 累计和 `score` | `round(max(10.0, min(98.0, score)), 1)` | `[10.0, 98.0]` | — | `enrich.py` L284 |

### 5.2 可复算案例（示意数据）

输入（示意数据）：`auction_pct = -0.50`、`ind_rel_open = +0.50`、`concept_rel_open = +0.80`、`concept_mean_rel_open = +0.40`、`rel_ind_open = -1.20`、`rel_concept_open = -1.50`、`prev_turnover = 4.0`、`prev_amp = 4.5`、`auction_amount = 3_500_000.0`、`unmatched_amount = 800_000.0`、`auction_delta_pct = +1.20`、`auction_amt_mult = 2.0`（经 `compute_signals` 判定命中 `["竞价弱转强", "强势补涨"]`，无风控信号）。

1. 基准分：`50.0`
2. 板块强度：`gn_sig = 0.6 × 0.40 + 0.4 × 0.80 = 0.56`；概念分 `min(12, 0.56 × 10) = +5.60`；行业分 `min(10, 0.50 × 8) = +4.00`；双共振（`0.50 >= 0.2` 且 `0.80 >= 0.25`）`+4.00` → 累计 `63.60`。
3. 相对折溢价：`rel_blend = 0.55 × (-1.20) + 0.45 × (-1.50) = -1.335`；`-(-1.335) × 5.5 = +7.3425`（未触及上限 `18.0`）→ 累计 `70.9425`。
4. 筹码稳定度：`(6.0 - 4.0) × 1.1 = +2.20`；`(6.0 - 4.5) × 1.0 = +1.50` → 累计 `74.6425`。
5. 流动性保护：`3,500,000 >= 3,000,000` → `+2.00` → 累计 `76.6425`。
6. 盘口与 9:20 演变：`unmatched_amount > 0` 加 `+4.00`；`delta >= 1.0` 且 `mult >= 1.5` 加 `+8.00`；无风控信号 `+0` → 累计 `88.6425`。
7. 限幅舍入：`round(clamp(88.6425, 10.0, 98.0), 1) = 88.6`（前端取整展示 `89`）。

---

## 6. 策略引擎与 8 套预设策略

### 6.1 策略编译、运算与排序边界

**当前实现**（`backend/strategy.py` L29–42, L197–402）：

- **安全边界**：完全采用结构化条件（字段 + 运算符 + 值），所有基础过滤和条件按 **AND** 逻辑组合，**不执行任意表达式字符串或 `eval`**。
- **校验限制**：最多 `40` 条条件；策略名称 `1~40` 字符；说明 `<= 300` 字符；文本值 `1~40` 字符；策略 ID 匹配 `^[a-z0-9][a-z0-9_-]{0,63}$`；`limit` 为 `None` 或 `1~500` 的整数；排序字段必须为 `float` 类型。
- **基础过滤（`base`）**：
  - `exclude_st`：`"ST" not in name.upper()`；
  - `valid_trade`：`auction_price > 0 and auction_volume > 0`；
  - `float_cap`：启用时 `float_market_cap` 必须非空，且满足闭区间 `[min, max]`（任一端可留空，但至少填一端）；
  - `exclude_star_bj`：剔除创业板 `30*`、科创板 `688*`/`689*` 与北交所 `.BJ` 或 `4*`/`8*`/`92*`（`strategy.py` L331–338）。
- **运算符语义**：
  - 数值运算符：`gt` (`>`), `gte` (`>=`), `lt` (`<`), `lte` (`<=`), `eq` (`==`), `ne` (`!=`), `between`（**闭区间** `v <= x <= v2`）。**缺失值（`None`）永远返回 `False`**（`strategy.py` L287–305）。
  - 文本运算符：`eq`, `ne`, `contains`, `contains_any`（按 `,` / `，` / `|` 切分多关键字，任一命中即 `True`）, `not_contains`, `startswith`, `not_startswith`。非字符串值永远返回 `False`（`strategy.py` L308–328）。
- **排序与并列规则**（`strategy.py` L375–388）：排序字段非空记录排在前（按 `desc` 升/降序，同值按 `thscode` 字典升序），缺失值排在最底（按 `thscode` 字典升序），随后按 `limit` 截断并赋 `rank = 1..N`。

### 6.2 8 套内置预设策略（v1.2.0）

**当前实现**（`backend/strategy.py` L44–253）：默认策略 ID 为 `preset_sector_dip`。旧版 3 套预设（`preset_standard`、`preset_relay`、`preset_dip`）记为 `LEGACY_PRESET_IDS`，在 `store.py` 迁移升级（`_STRATEGIES_VERSION = 5`）时自动刷新为以下 8 套（完整保留用户自定义策略）。

| 策略 ID | 名称 | 基础过滤（除注明外均开启去 ST、有效成交、去双创/北交） | 条件明细（全部 AND） | 排序与上限 |
|---|---|---|---|---|
| `preset_sector_dip`（默认） | 行业+概念双共振低吸 | 流通市值 `30~600 亿` | `ind_rel_open >= 0.2`、`concept_rel_open >= 0.2`、`rel_ind_open <= -0.8`、`auction_pct ∈ [-3.5, 0.5]`、`prev_turnover <= 6.0`、`prev_amp <= 6.0`、`ret_3d >= -3.0`、`prev_amount >= 1 亿` | `rel_concept_open` 升序，限 `8` 只 |
| `preset_v2_median_dip` | 中位主线广度精选 | 流通市值 `30~600 亿` | `ind_rel_median >= 0.15`、`concept_rel_median >= 0.15`、`concept_red_ratio >= 50.0`、`rel_ind_median <= -0.8`、`auction_pct ∈ [-3.5, 0.5]`、`prev_turnover <= 6.0`、`prev_amp <= 6.0`、`ret_3d >= -3.0`、`prev_amount >= 1 亿` | `rel_concept_median` 升序，限 `8` 只 |
| `preset_dragon_dip` | 主线真龙多头低吸 | 流通市值 `30~600 亿` | `lu_20d >= 1`、`prev_limit_ups == 0`、`ma20_bias ∈ [0, 20]`、`ind_rel_median >= 0.15`、`concept_rel_median >= 0.15`、`concept_red_ratio >= 50.0`、`rel_ind_median <= -0.6`、`auction_pct ∈ [-3.5, 0.5]`、`prev_turnover <= 8.0`、`prev_amp <= 7.0`、`ret_3d >= -3.0`、`prev_amount >= 1.5 亿` | `rel_concept_median` 升序，限 `6` 只 |
| `preset_zt_pullback` | 涨停基因分歧承接 | 流通市值 `30~600 亿` | `lu_20d >= 1`、`prev_limit_ups == 0`、`rel_ind_open <= -0.5`、`auction_pct ∈ [-3.5, 0.0]`、`prev_turnover <= 8.0`、`prev_amp <= 7.0`、`prev_amount >= 1 亿` | `rel_concept_open` 升序，限 `8` 只 |
| `preset_yang_wash` | 强阳洗盘承接 | 流通市值 `30~600 亿` | `prev_pct ∈ [2.5, 7.5]`、`prev_close_pos >= 0.65`、`prev_turnover <= 8.0`、`ind_rel_open >= 0.0`、`auction_pct ∈ [-3.0, 0.0]`、`prev_amount >= 1 亿` | `alpha_score` 降序，限 `8` 只 |
| `preset_dragon_surge` | 超强龙头·顺风加速 | 去 ST、有效成交、**开放主板+创业板**（`exclude_star_bj=False`，条件排除 `688`/`689`/`.BJ`）、流通市值 `≥ 20 亿` | `mkt_red_ratio >= 55.0`、`prev_lu_open_prem >= 1.0`、`touch_lu_10d >= 1`、`ret_10d ∈ [10, 40]`、`ma5_ma20_spread > 0`、`concept_rel_median >= 0.25`、`concept_red_ratio >= 60.0`、`auction_pct ∈ [0.5, 4.5]`、`prev_amount >= 2 亿`、`ticker` 开头不是 `688`/`689`、`thscode` 不包含 `.BJ` | `alpha_score` 降序，限 `5` 只 |
| `preset_relay_turn` | 首板弱转强 / 断板反包 | 流通市值 `20~400 亿` | `signal_tags` 包含任一 `首板弱转强,断板反包,连板加速`、`signal_tags` 不包含 `竞价强转弱`、`ret_20d < 35.0`、`prev_amount >= 8000 万` | `alpha_score` 降序，限 `10` 只 |
| `preset_mainline_surge` | 主线概念强势抢筹 | 流通市值 `20~350 亿` | `concept_rel_open >= 0.3`、`concept_strong_n >= 2`、`auction_pct ∈ [1.0, 5.5]`、`auction_amount >= 500 万`、`auction_yesterday_ratio_pct ∈ [0.8, 12.0]`、`auction_unmatched > 0`、`ret_20d < 30.0` | `alpha_score` 降序，限 `10` 只 |

---

## 7. T+0 / T+1 / 总盈亏计算与取值状态机

**当前实现**（`backend/performance.py` L1–315、`backend/service.py` L26–34）：

### 7.1 收益率公式（内部小数制，`0.05 = +5.00%`）

1. **竞价相对昨收比值（`auction_ratio`，`performance.py` L51–57）**：
   - 优先：`auction_price / pre_close_price`（两者均 `> 0`）；
   - 兜底：若缺价且 `auction_pct > -100`，取 `1.0 + auction_pct / 100.0`；否则 `None`。
2. **T+0（出票日相对竞价价涨跌，`performance.py` L60–64）**：
   $$\text{T+0} = \frac{1 + \text{pct\_vs\_prev}_{d_0}}{\text{auction\_ratio}} - 1 \equiv \frac{\text{last\_price}_{d_0}}{\text{auction\_price}_{d_0}} - 1$$
   其中 $\text{pct\_vs\_prev}_{d_0} = \text{last\_price}_{d_0} / \text{prev\_close}_{d_0} - 1$。任一价格 `<= 0` 或缺失时返回 `None`。
3. **T+1（次一交易日涨跌，`performance.py` L301–309）**：
   $$\text{T+1} = \frac{\text{last\_price}_{d_1}}{\text{prev\_close}_{d_1}} - 1$$
   其中 $d_1$ 为 `next_trading_day(d_0)`，且 $d_1 \le \text{today}$；次日未到或停牌/缺数据时为 `None`。
4. **总盈亏（复利累计，`performance.py` L67–72）**：
   - 若 `T+0 is None` → `None`；
   - 若 `T+1 is None` → `T+0`；
   - 否则 → `(1 + T+0) * (1 + T+1) - 1`（在 T+0 与 T+1 之间无除权除息时等价于 `T+1 现价 / 竞价价 - 1`；除权日按复权连乘计算）。
5. **汇总统计（`service.py` L26–34）**：仅对非空样本统计 `n`、`avg = sum(vals) / n`、`win_rate = count(v > 0) / n`（注意严格大于 `0` 计为盈利）。

### 7.2 单日涨跌取值优先级与状态码

| 优先级 | 条件 | 数据源 | 返回状态 (`t0_status` / `t1_status`) | 说明 |
|---:|---|---|---|---|
| 1 | `closes/<day>.parquet` 已存在 | 冻结文件（历史日缺股时用 `kline_daily` 按缺失个股补齐，整体返回状态仍为 `frozen`） | `frozen` | `performance.py` L261–268 |
| 2 | `day == today` 且 `< 09:25:00` | 不拉取 | `pending` | 开盘前显示 `-`（L272–273） |
| 3 | `day == today` 且 `>= 15:05:00` | 尝试实时冻结 `freeze(today)` 并回读；失败退回实时行情 | `frozen`（失败转 `live`/`error`） | 冻结会强制清空 10s 缓存（L163–164, L274–281） |
| 4 | `day == today` 盘中 `09:25~15:05` | `MarketAccess.get_realtime_stocks()`（10s 内存缓存，丢弃时间戳非今日的记录） | `live`（异常时 `error`） | L120–155, L282–287 |
| 5 | `day < today` 且无冻结文件 | TSP 本地 `kline_daily/date=<day>/*.parquet` 相对前一本地日 K 收盘价计算（复权口径以 TSP 本地数据为准） | `kline`（无数据时 `missing`） | L193–220, L288–290 |
| 6 | 其余（未来日期或空名单） | 空 | `pending` / `empty` | L291, L298–299 |

- **次一交易日推断（`next_trading_day`，`performance.py` L240–260）**：优先读 fuyao 交易日历（按日缓存，且仅在 `day >= min(calendar)` 时采用，防止早于日历起始日时误取日历首日）；无日历或超出日历范围时查本地 `kline_daily`/`snapshots`/`closes` 已知交易日；若均无后续日期且 `today` 与 `day` 之间存在未记录的工作日，按 **fail-closed** 返回 `None`（不误把跨多日行情当作 T+1）。

### 7.3 可复算案例（示意数据）

- 出票日昨收 `10.00`、竞价价 `10.20`（`auction_ratio = 1.02`）、收盘价 `10.50`（`pct_vs_prev = +0.05`）→ `T+0 = (1 + 0.05) / 1.02 - 1 = +0.02941176`（展示 `+2.94%`）。
- 次日收盘价 `10.71`（`prev_close = 10.50`）→ `T+1 = 10.71 / 10.50 - 1 = +0.02`（展示 `+2.00%`）。
- 总盈亏 = `(1 + 0.02941176) × (1 + 0.02) - 1 = +0.05`（展示 `+5.00%`）。

---

## 8. Polars 本地历史回测引擎与实盘差异

**当前实现**（`backend/enrich.py` L41–52, L736–1170；`backend/api.py` L141–147）：

### 8.1 回测数据构建与样本区间

1. **前置门槛**：本地 `kline_daily_enriched` 至少需 **30 个交易日**，否则报错（`L738–739`）。API 侧 `days` 参数限幅至 `[30, 500]`，默认 `232`（`api.py` L43, L144）。
2. **有效交易日截取与停牌保护**：剔除最早 25 个预热日及最后 1 个无 T+1 日期（`all_dates[25:-1]`），再按 `max_days` 截尾；要求当日 `open > 0`、`close > 0`、`volume > 0`，且**次日记录 `next_date` 必须严格等于全市场次一交易日且 `next_vol > 0`**（防止标的次日停牌时 `shift(-1)` 跨期取得复牌日收益）；同时强制要求 **`-8.5 <= auction_pct <= 8.5`**（**代码注释声明**用于排除一字涨跌停不可成交标的，属近似规则：无法拦截 ST ±5% 一字板，且会过滤双创/北交超 ±8.5% 的正常高低开）。
3. **收益与超额定义**（全市场等权均值以非 ST 沪深主板+双创股票为基准，排除北交所）：
   - `t0 = close / open - 1`、`t0_ex = t0 - _mkt_t0`
   - `t1 = next_close / close - 1`
   - `total = next_close / open - 1`、`tot_ex = total - _mkt_tot`
   - `max_t1 = next_high / open - 1`，输出 `max_t1_1pct` 为 `max_t1 > 0.01` 的占比（`%`，保留 1 位小数）
   - `day_ex_win`：有出票的交易日中，当日出票平均 `t0_ex > 0` 的天数占比（`%`）。
4. **4 组汇总窗口**（`L1040–1041, L1162–1170`）：
   - `d120`：最近 120 个有效交易日；
   - `d232`：本次截取后的全部有效交易日（最多 `max_days`）；
   - `is`（样本内）：`date < mid_date`（`mid_date = all_dates[len(all_dates) // 2]`）；
   - `oos`（样本外）：`date >= mid_date`。

### 8.2 实盘 vs 回测口径差异与潜在风险

**潜在风险**（源码直接核验 `enrich.py` L760–1134）：使用历史回测评估策略时，需特别注意以下与 9:25 实盘的差异：

| 维度 | 9:25 实盘扫描 | 本地日 K 历史回测 | 影响说明 |
|---|---|---|---|
| 竞价价、流通市值与复权口径 | fuyao `auction_price` 与按最新价动态计算的 `float_market_cap` | A 股集合竞价成交价即当日开盘价，故以日 K `open` 近似 `auction_price`；流通市值优先按 `pre_close_price * float_shares` 计算，缺失 `float_shares`（如本地 `instruments.parquet` 仅含沪市时）自动由 `prev_amount / (prev_turnover / 100)` 兜底；缺失名称由 `ext_hy_ths` `股票简称` 兜底，确保沪深全市场覆盖与深市 ST 过滤 | 兜底流通市值与历史真实流通市值一致；本扩展不做二次复权 |
| 行业/概念/ST 归属 | 优先读取 `taxonomy/` 当日归档（无历史归档时回退最新本地表） | 使用当前最新 `ext_hy_ths` / `ext_gn_ths` / `instruments.parquet` 关联全历史 | **历史回测仍存在静态标签前视/归属漂移**（实盘重算自启用归档起已消除漂移） |
| 纯盘口与 9:20 字段 | 全部 63 注册字段生效 | 仅 `BACKTEST_SUPPORTED_FIELDS`（**50** 字段）生效；不支持的 13 个字段条件会被**跳过**并列在 `skipped_fields`，不支持的排序字段自动回退 `alpha_score` 降序 | 跳过的 13 字段：`auction_volume`、`auction_amount`、`auction_unmatched`、`auction_turnover_pct`、`auction_yesterday_ratio_pct`、`auction_volume_ratio`、`last_price`、`unmatched_amount`、`auction_pct_920`、`auction_amount_920`、`auction_delta_pct`、`auction_amt_mult`、`calc_vol_ratio` |
| 排序空值与全量概念回填 | 排序空值置底保留；概念回填全市场所有行；并列按名称字典序升序 | **已对齐**：回测排序改用 `nulls_last=True`；`sym_gn` 改由全量 `df` join `c_stats`；并列按名称字典序升序 | 实盘与回测概念回填及排序空值语义已一致 |
| `alpha_score` 构成 | 含板块 + 折溢价（无板块时走 `-auction_pct × 2.5` 兜底）+ 筹码 + 流动性保护 + 盘口/9:20 + 风控 `-6` | **仅含板块 + 折溢价 + 筹码**（不含流动性、盘口、9:20、风控扣分，且无行业/概念时直接填 `0.0` 无竞价涨幅兜底） | 无板块归属标的最多相差 12 分；排序靠前标的可能与实盘偏差 |
| `signal_tags` 构成 | 13 项完整信号（7 机会 + 6 风控）；缺失连板数按 `0` 处理 | **生成 7 项日 K 可还原信号**（4 机会：`首板弱转强`/`连板加速`/`断板反包`/`强势补涨` + 3 风控：`高位破位`/`追高警示`/`爆量分歧`；不含 9:20 与盘口类信号） | 依赖 `竞价强转弱`/`大单抢筹`/`放量点火`/`大单压盘` 等盘口信号的条件仅在实盘生效 |
| 滚动窗口、舍入与基础开关 | `ma20` `min_samples=5`、`lu_20d` `min_samples=1`；近 25 分区窗口（停牌 ≥5 天 `ret_20d` 为 `None`）；日 K 与截面先 `round(2/3)` 再判定；`base.valid_trade` 可开关；`/picks` 统计输出**小数** | `ma20`/`lu_20d` 均需满 20 期；加载全年日 K；全程 Float64 不舍入直接判定；面板全局强制 `open/close/volume > 0`（无视 `valid_trade=False`）；回测统计输出**百分数** | 上市不足 20 日新股、停牌股与阈值临界点标的在实盘与回测中可能命中结果不同 |
| 每日最大出票数 | 策略 `limit` 为 `None` 时不限 | `limit` 为 `None` 时默认截断为 **`15` 只/日**（`L1114`） | 未设上限的自定义策略回测仅统计每日 Top 15 |
| 交易成本 | 未扣除佣金/印花税/滑点 | 未扣除佣金/印花税/滑点；额外强制过滤 `|auction_pct| <= 8.5%` | 回测收益为毛收益，未计交易费用 |
