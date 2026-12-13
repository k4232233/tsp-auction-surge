# 审查报告：algorithms-and-signals.md 与源码一致性及算法风险检查

> **审查对象**：[algorithms-and-signals.md](algorithms-and-signals.md)（v1.1.0 算法说明）
> **审查日期**：2026-12-13
> **审查方式**：逐条对照 `backend/enrich.py`、`backend/fields.py`、`backend/strategy.py`、`backend/performance.py`、`backend/service.py`、`backend/scanner.py`、`backend/store.py`、`frontend/src/Page.tsx`、`frontend/src/StrategyEditor.tsx` 及 `tests/test_auction_surge.py` 当前源码，并结合 AST 提取与脚本边界复算验证（见 §5）。
> **结论概览**：原文档主体准确、引用行号有效，共排查出 **18 项文档问题（D1–D18）** 与 **18 项实现/量化方法论风险及待确认事项（R1–R18）**。截至目前：**D1–D18 全部文档问题已修订**；**R1、R2、R3、R4（口径确认）、R11（归档已启用）、R12（回测空词元）、R14、R16** 均已落地修复；其余项（R5–R10、R13、R15、R17–R18）待后续按需处理。

---

## 1. 问题总览

### 1.1 文档问题（D 类：D1–D18 已全部在原文档修复）

| 编号 | 类型 | 严重度 | 原文位置 | 问题摘要 |
|---|---|---|---|---|
| D1 | 事实错误 | **高** | §8.2「纯盘口与 9:20 字段」 | 回测支持字段数写成 32 个，实际 `BACKTEST_SUPPORTED_FIELDS` 为 **33** 个 |
| D2 | 遗漏关键差异 | **高** | §8.2 | 遗漏回测**丢弃排序字段为空的标的**（实盘置底保留）及**非 `normal` 股在回测中全无概念字段**（实盘全回填） |
| D3 | 公式单位不完整 | 中 | §1.1 表格 | `auction_pct`、`auction_turnover_pct`、`auction_yesterday_ratio_pct` 单位为 `%`，但公式列漏写 `× 100` |
| D4 | 表述不严谨 | 中 | §7.1 第 4 条 | “总盈亏等价于 `T+1 现价 / 竞价价 − 1`”在 T+0 与 T+1 之间除权除息时不成立 |
| D5 | 遗漏差异 | 中 | §8.2「`alpha_score` 构成」 | 行业与概念均缺失时，实盘有 `-auction_pct × 2.5` 兜底，回测直接填 `0.0`，原文未写 |
| D6 | 遗漏说明 | 中 | §1 表格、§3 | 增强字段虽不入快照 Parquet，但随正式出票写入 `picks/*.json`；历史快照重算用的是**当前**行业/概念表 |
| D7 | 遗漏说明 | 中 | §3.2 | 行业截面无最小样本门槛；非有效股（ST/科创/北交/零成交）也会被回填截面字段、信号与评分 |
| D8 | 遗漏差异 | 中 | §8.2 | 遗漏实盘先 `round(..., 2/3)` 再判定 vs 回测 Float64 全精度判定；遗漏回测忽略 `base.valid_trade=False` 及实盘 25 分区窗口对停牌股 `ret_20d` 的截断差异 |
| D9 | 表述歧义 | 低 | §8.2「`signal_tags` 构成」 | “无 `not is_s2w` 过滤”适用于**首板弱转强 / 连板加速 / 断板反包** 3 项，不只是连板加速 |
| D10 | 遗漏差异 | 低 | §8.2 | 遗漏实盘 vs 回测的 `rolling` 最小样本数、领涨概念并列取舍方向、输出单位（小数 vs 百分数）和缺失连板数语义差异 |
| D11 | 表述不精确 | 低 | §2.1 | 是否启用内存 9:20 基线**仅判断 `auction_pct_920 is None`**，触发后两字段一起替换；且 `delta` 用舍入前 `p920` 计算 |
| D12 | 表述矛盾 | 低 | §4 表头 | 表头写“所有子条件均为 AND，闭区间包含端点”，但表内有多处 `∨` 和严格不等式（`<`、`>`） |
| D13 | 证据等级未标注 | 低 | §1.1、§2.3、§4、§8.1 | 若干结论来自代码推断或注释声明（如 `auction_unmatched` 正负号语义、日 K `volume` 单位），却写成了已确认事实 |
| D14 | 表述不精确 | 低 | §3.2 | `med_pct` 使用 `mkt_sorted[len // 2]`，偶数样本取**上中位数**而非两数平均 |
| D15 | 遗漏说明 | 低 | §3 / §4 | 未说明 `market_summary.signals` 的统计过滤口径（不校验 `auction_price > 0`），以及 `ALL_FIELDS` 之外的运行时附加字段（`signals`、`rank`、`t0`/`t1`/`total`） |
| D16 | 表述不精确 | 低 | §2.2 | “最近 25 个交易日”实际是最近 25 个本地 `date=` 目录分区，不对照交易日历 |
| D17 | 案例不完整 | 低 | §5.2 | 评分案例缺少 `auction_pct`，无法联合调用 `compute_signals` 完整复算 |
| D18 | 措辞含糊 | 低 | §8.2 第 1 行 | “实盘与开盘价在 A 股一致”表述不精确；冻结文件被日 K 部分补齐时状态仍返回 `frozen` 未在 §7.2 说明 |

### 1.2 实现与量化方法论风险（R 类：源码或算法本身存在潜在缺陷、偏差或待确认点）

| 编号 | 类型 | 严重度 | 源码位置 | 问题摘要 |
|---|---|---|---|---|
| R1 | 潜在缺陷（**已修复**） | **高** | `performance.py` L240–260、`service.py` L23, L186–195 | CSV 导出已改为近 1 年（`MAX_EXPORT_DAYS = 365` 自然日窗口），且 `next_trading_day` 增加 `day >= min(calendar)` 防护 |
| R2 | 潜在缺陷（**已修复**） | **高** | `enrich.py` | 回测 `next_close`/`next_high` 已增加 `next_date == _expected_next_date & next_vol > 0` 校验，杜绝停牌跨期收益失真 |
| R3 | 潜在缺陷（**已修复**） | **高** | `enrich.py` | 回测 `sym_gn` 已改由全量 `df` join `c_stats`，且排序改为 `nulls_last=True` 保留排序空值标的，与实盘完全对齐 |
| R4 | 已确认（**已补文档**） | 中 | `enrich.py` L412–451, L814；`performance.py` L193–220 | 已确认日 K 复权口径直接以 TSP 本地数据为准（本扩展不做二次复权），并在文档中明示 |
| R5 | 潜在风险 | 中 | `enrich.py` L404–407, L496–500 | 不校验最新日 K 分区是否为上一交易日；若昨日日 K 未同步，所有“昨日”特征静默错位一天且进程内缓存当天不失效 |
| R6 | 潜在风险 | 中 | `enrich.py` L615–620 | 行业截面无最小样本数门槛，单股/极小样本行业均值被个股自身主导，导致行业共振与相对折溢价失真 |
| R7 | 潜在风险 | 中 | `enrich.py` L1044 | 回测一字板过滤统一用 `±8.5%`，关闭去 ST 时拦不住 ±5% 一字板，关闭去双创/北交时会误杀大量 ±8.5%~±29% 正常可成交标的 |
| R8 | 口径偏差 | 中 | `enrich.py` L482, L822 | `prev_amp` 分母用昨日收盘价而非前日收盘价，与 A 股通用振幅口径存在偏差（涨停日低估 ~9.1%，跌停日高估 ~11.1%） |
| R9 | 潜在风险 | 中 | `performance.py` L51–64, L308；`store.py` L343 | T+0 依赖实时/日 K 与 fuyao 快照两处昨收完全一致才等价于 `last_price / auction_price - 1`，而 `closes` 已存 `last_price` 却未直接使用 |
| R10 | 方法论风险 | 中 | `strategy.py` L77；`enrich.py` L1040 | 回测 IS/OOS 仅为日期中点对半切分，且预设策略在全样本上调参，后半段并非真正样本外（存在过拟合高估风险） |
| R11 | 潜在风险（**已缓解**） | 中 | `store.py`、`enrich.py` | 已新增 `taxonomy/` 内容哈希去重每日归档，历史重算优先按 `<= target_date` 读取归档防漂移（早于首次归档仍回退当前表） |
| R12 | 实现缺陷（**部分已修**） | 低 | `enrich.py`、`strategy.py` | 回测 `contains_any` 空词元已改为 `pl.lit(False)` 与实盘一致（`validate_strategy` 拦截可按需补强） |
| R13 | 设计观察 | 低 | `enrich.py` L277–283 | `竞价强转弱`（−14 再 −6）与 `追高警示`（溢价扣分再 −6）在 `alpha_score` 中存在叠加惩罚 |
| R14 | 潜在风险（**已修复**） | 低 | `enrich.py` | 概念噪声 `ST` 已改为词边界正则 `(?:^|[^A-Za-z])ST(?![A-Za-z])`，不再误删 `BEST芯片`/`MSTAR` |
| R15 | 潜在风险 | 低 | `performance.py` L247–249 | 无日历走本地已知交易日分支时，直接取大于 `day` 的首个日期，未做中间工作日缺口检查 |
| R16 | 不一致（**已修复**） | 低 | `enrich.py` | 实盘与回测领涨概念并列取舍已统一为名称字典序升序 |
| R17 | 接口与文案 | 低 | `enrich.py` L214, L1166–1167；`Page.tsx` L136 | `alpha_score` 文案多处写“0~100”而实际为 `[10, 98]`；回测响应键名固定为 `d232`，但实际随 `days`（30~500）动态变化 |
| R18 | 待业务确认 | 低 | `enrich.py` L122–129 | “首板弱转强”实际规则为“昨日首板涨停且今日平高开 0~5.5%”，与常见短线术语（前日烂板/炸板次日转强）存在语义偏差 |

---

## 2. 文档问题详情与修改建议（D 类）

### D1【高】回测支持字段数量错误：32 → 33

- **原文**：§8.2「仅 `BACKTEST_SUPPORTED_FIELDS`（32 字段）生效」。
- **源码证据**：`backend/enrich.py` L42–52 定义的 `BACKTEST_SUPPORTED_FIELDS` 经 AST 解析计数为 **33** 个（去重后 33 个）。
- **回测不支持的 13 个字段**（46 − 33）：
  `auction_volume`、`auction_amount`、`auction_unmatched`、`auction_turnover_pct`、`auction_yesterday_ratio_pct`、`auction_volume_ratio`、`last_price`、`unmatched_amount`、`auction_pct_920`、`auction_amount_920`、`auction_delta_pct`、`auction_amt_mult`、`calc_vol_ratio`。
- **修改建议**：将 `32 字段` 更正为 `33 字段`，并在 §8.2 明确列出会被跳过的 13 个字段，便于策略编写者核对哪些条件在回测中不会生效。

### D2【高】遗漏两项核心实盘 vs 回测行为差异

1. **排序字段为空的标的处置相反**：
   - **实盘**（`backend/strategy.py` L379–384）：将排序字段为 `None` 的命中标的排在非空标的之后（置底），未达 `limit` 时**依然出票**。
   - **回测**（`backend/enrich.py` L1115）：`sub = panel.filter(expr & pl.col(sort_field).is_not_null())` 直接**过滤丢弃**排序字段为空的标的。
2. **非 `normal` 股在回测中完全缺失概念字段**：
   - **实盘**（`backend/enrich.py` L648–662）：遍历全部股票回填概念字段（含 ST、科创板、北交所）。
   - **回测**（`backend/enrich.py` L887–915）：概念映射 `gn_daily` 和 `sym_gn` 仅由 `normal`（已剔除 ST、科创 `688/689`、北交 `.BJ`）构造再 left join 回 `df`，导致 ST/科创/北交在回测中**全无概念数据**（但行业 `ind_agg` 按 `["date", "industry"]` join，仍可拿到行业数据）。
- **修改建议**：在 §8.2 差异表中新增这两行，提醒用户关闭 `exclude_st` / `exclude_star_bj` 或按可空字段排序时，回测与实盘结果会产生结构性偏差。

### D3【中】§1.1 百分数字段公式缺少 `× 100`

- **原文**：§1.1 表格中，单位标注为 `%`，但公式列写成：
  - `auction_pct`：`竞价价 / 昨收 - 1`
  - `auction_turnover_pct`：`竞价量(股) / 流通股本`
  - `auction_yesterday_ratio_pct`：`竞价量 / 昨日全天成交量`
- **源码证据**：`tests/test_auction_surge.py` L268 明确验证 `auction_volume * 100 / float_shares * 100`，与 §2.2 中 `prev_pct` 的 `(C_0 / C_{-1} - 1) × 100` 写法不一致。
- **修改建议**：统一在三个公式后补齐 `× 100`，与 `%` 单位和 §2.2 保持一致。

### D4【中】总盈亏等价式在除权除息日不成立

- **原文**：§7.1 第 4 条写“`(1 + T+0) × (1 + T+1) − 1`（等价于 `T+1 现价 / 竞价价 − 1`）”。
- **源码证据**：`backend/performance.py` L60–72、L301–309。T+1 使用次日行情自带的 `prev_close`（除权日为交易所调整后的除权参考昨收）。
- **分析**（代码推断）：若 T+0 与 T+1 之间发生除权除息，`prev_close_{d1} ≠ close_{d0}`，此时连乘结果按复权口径反映真实持有收益，但数值不再等于未复权的 `T+1 现价 / 竞价价 − 1`。
- **修改建议**：补充前提条件“（在 T+0 与 T+1 之间无除权除息时等价于 `T+1 现价 / 竞价价 − 1`；除权日按复权连乘计算）”。

### D5【中】回测 `alpha_score` 缺少无板块时的竞价涨幅兜底

- **原文**：§8.2 仅写回测评分“不含流动性、盘口、9:20 与风控扣分”。
- **源码证据**：
  - 实盘 `backend/enrich.py` L251–254：当 `rel_ind_open` 与 `rel_concept_open` 均为空时，走 `-auction_pct × 2.5` 兜底（限幅 `[-12.0, +10.0]`）。
  - 回测 `backend/enrich.py` L955–961：`coalesce([rel_ind_open, rel_concept_open]).fill_null(0.0)` 直接填 `0.0`，无兜底分支。
- **修改建议**：在 §8.2「`alpha_score` 构成」行补充该差异（无行业/概念归属标的最多可相差 12 分）。

### D6【中】增强字段持久化位置与历史重算口径

- **原文**：§1 表格仅写 `ENRICHED_FIELDS`“内存实时计算（不落盘快照 Parquet）”。
- **源码证据**：
  - `backend/scanner.py` L251–264：正式出票名单来自 `enriched_rows`，因此增强字段（含 `signals`、`alpha_score`）会随 `picks/<date>.json` 落盘。
  - `backend/service.py` L111–134：读取正式出票时按 `{**enr, **it}` 合并（正式记录字段优先，仅在旧记录缺少 `signals`/`signal_tags`/`alpha_score` 时由增强快照补齐）。
  - `backend/service.py` L47–64 与 `backend/enrich.py` L518–520：历史快照重算时，日 K 严格按 `date < 目标日` 读取，但行业与概念读取的是**查询当下**的 `ext_hy_ths` / `ext_gn_ths`。
- **修改建议**：在 §1 补充“不入快照 Parquet，但随正式出票写入 `picks/<date>.json`”；在 §3 补充历史重算使用当前行业/概念映射的说明。

### D7【中】行业截面无最小样本门槛，且非有效股仍被回填

- **源码证据**：
  - `backend/enrich.py` L615–620：`ind_stats` 对所有行业均计算，**不设**样本数门槛；仅概念截面（L622）与领涨行业 Top 3（L697）要求当日有效股 `>= 5` 只。
  - `backend/enrich.py` L631–673：截面回填、12 项信号及 `alpha_score` 面向**全市场所有行**（含未参与截面统计的 ST、科创、北交与零成交标的）。
  - `backend/enrich.py` L689：领涨行业展示名取 `ind_name.split("-", 1)[0]`，但分组键为行业全名，因此 Top 3 可能出现同名一级行业（前端点击按一级名关键词过滤会同时命中其下属子行业）。
- **修改建议**：在 §3.2 补齐这三项边界规则。

### D8【中】遗漏 3 项易被忽视的实盘 vs 回测执行细节差异

- **源码证据**：
  1. **舍入时机不同**：实盘（`enrich.py` L471–486, L638–661）将日 K 与截面字段先 `round(..., 2)` / `round(..., 3)` 后再参与信号与策略条件比较；回测（L814–830, L925–930）全程以 Float64 全精度直接比较，临界阈值处可能命中结果不一致。
  2. **`base.valid_trade` 开关**：回测在面板构建阶段（L841–843）已全局强制 `open > 0 & close > 0 & volume > 0`，不再读取策略的 `base.valid_trade`；即便策略设为 `False`，回测也不会保留零成交日。
  3. **停牌股 `ret_20d` 窗口差异**：实盘 `load_kline_features`（L407）仅加载最近 25 个本地日期目录，个股若在该窗口停牌 ≥ 5 天（无行）则有效行数 `< 21`，`ret_20d` 为 `None`；回测读取全年日 K，同一只股的 `shift(20)` 仍有值。
- **修改建议**：合并补充进 §8.2 实盘 vs 回测差异表。

### D9【低】回测缺少 `not is_s2w` 过滤的范围表述歧义

- **原文**：§8.2 写“`连板加速` 不检未匹配量，且无 `not is_s2w` 过滤”。
- **源码证据**：`backend/enrich.py` L971–986 中，**首板弱转强、连板加速、断板反包** 3 项信号在回测中均无 `not is_s2w` 条件（因无 9:20 基线）。
- **修改建议**：改为“首板弱转强 / 连板加速 / 断板反包 3 项均无 `not is_s2w` 排除；其中连板加速另外不校验 `auction_unmatched > 0`”。

### D10【低】遗漏实盘 vs 回测的聚合与格式差异

| 维度 | 实盘 | 回测 | 源码 |
|---|---|---|---|
| `ma20` 最小样本数 | `rolling_mean(20, min_samples=5)` | `rolling_mean(20)`（需满 20 期） | `enrich.py` L441 vs L804 |
| `lu_20d` 最小样本数 | `rolling_sum(20, min_samples=1)` | `rolling_sum(20)`（需满 20 期） | `enrich.py` L444 vs L796 |
| 领涨概念并列取舍 | `max(..., key=(avg, strong_n, c))`（名称字典序**最大**） | `sort(["_gn_avg", "_gn_strong_n", "concept"], descending=[True, True, False]).first()`（名称字典序**最小**） | `enrich.py` L650–653 vs L903–909 |
| 缺失连板数语义 | `int(_finite(...) or 0)` 视作 `0` | 保留 `null`，比较结果为 `null`（不命中） | `enrich.py` L99–101 vs L972–985 |
| 统计结果单位 | `/picks` 的 `stats` 为**小数**（`0.05` = 5%） | `/strategies/backtest` 为**百分数**（收益保留 2 位，胜率保留 1 位） | `service.py` L26–34 vs `enrich.py` L1150–1159 |

- **修改建议**：以精简补充行写入 §8.2。

### D11【低】9:20 基线合并条件与舍入顺序

- **源码证据**：`backend/enrich.py` L539–548：`if p920 is None and baseline_920 and sym in baseline_920: p920, a920 = baseline_920[sym]`。仅检查 `auction_pct_920 is None`，一旦满足便同时覆盖 `p920` 与 `a920`；此外 `r["auction_pct_920"]` 存储 2 位舍入值，但 `auction_delta_pct` 用舍入前的原始 `ap - p920` 计算后再舍入。
- **修改建议**：在 §2.1 写清该判定条件与舍入顺序。

### D12【低】§4 表头表述与表内容自相矛盾

- **原文**：“触发条件（所有子条件均为 AND，闭区间包含端点）”。
- **问题**：表中第 5、6、7、8、10、11 条明确含 `∨`（OR），第 1、2 条含严格不等式 `<`、`>`。
- **修改建议**：改为“除显式标注 `∨` 的括号分组外均为 AND；`a <= x <= b` 为闭区间，`<` / `>` 为开区间”。

### D13【低】部分推断与注释声明未标注证据等级

以下表述缺少直接代码/外部契约验证，应按证据规则区分标注：
- §1.1 `auction_unmatched`“正数为买盘未匹配，负数为卖盘未匹配”及 §4 第 11 条“≥500 万卖盘压单”：`fields.py` 无符号语义说明，属从 `enrich.py` 逻辑反推的**代码推断**（需对照 fuyao 接口文档确认）。
- §2.3 日 K `volume` 单位为“手”、与 TSP `auction_vol_ratio` 完全同口径：仅来源于 `enrich.py` L427、L569 注释，未在 TSP 宿主侧核验，应标为**代码注释声明**。
- §8.1 `±8.5%` 过滤目的为“排除一字涨跌停不可成交标的”：源于 `enrich.py` L1043 注释，属近似规则（见 R7）。

### D14【低】中位数 `med_pct` 偶数样本口径

- **源码证据**：`backend/enrich.py` L606–607 为 `mkt_sorted[len(mkt_sorted) // 2]`。对偶数长度样本（如 `[1, 2, 3, 4]`）返回 `3.0`（上中位数），而非数学平均中位数 `2.5`。
- **修改建议**：在 §3.2 注明“偶数样本取排序后 `len // 2` 处的上中位数”。

### D15【低】`market_summary.signals` 统计口径与非注册附加字段未说明

- **源码证据**：
  - `backend/enrich.py` L676–685：`market_summary.signals` 统计条件为 `ap is not None`、`auction_volume > 0`、非 ST、非科创/北交（与 §3.2 截面有效股相比**未检查 `auction_price > 0`**）。
  - `backend/fields.py` `ALL_FIELDS` 为 46 个注册字段，运行时每条出票记录还附加 `signals`（徽章列表）、`rank`、`t0`、`t1`、`total` 等未在 `ALL_FIELDS` 中注册的字段。
- **修改建议**：在 §1 区分“注册字段（46 个）”与“运行时附加字段”，在 §4 补一句全市场信号计数口径。

### D16【低】“最近 25 个交易日”实际为最近 25 个本地日期目录

- **源码证据**：`backend/enrich.py` L404–407 截取的是 `kline_daily_enriched` 下 `date < target_date` 的最后 25 个目录，未校验交易日连续性。
- **修改建议**：改述为“最近 25 个本地日 K 日期分区（本地若缺日则实际自然跨度大于 25 个交易日）”。

### D17【低】§5.2 评分案例缺少 `auction_pct`

- **问题**：§5.2 案例输入未提供 `auction_pct`。若直接调用 `compute_signals(row)` 会因 `ap is None` 提前返回空列表，无法完整走通“信号 → 评分”联算。
- **验证**：补入 `auction_pct = -0.5` 后，`compute_signals` 命中 `["竞价弱转强", "强势补涨"]`（无风控信号），`compute_alpha_score` 仍精确为 `88.6`。
- **修改建议**：案例输入补入 `auction_pct = -0.5` 并列出命中的信号标签。

### D18【低】两处局部措辞完善

- §8.2 第 1 行“实盘与开盘价在 A 股一致”改为“A 股集合竞价成交价即当日开盘价，故回测以 `open` 近似 `auction_price`；实盘流通市值按最新价动态计算，回测按昨收 × 当前流通股本估算”。
- §7.2 第 1 行补充：历史日冻结文件缺股并用 `kline_daily` 补齐后，接口返回的 `t0_status` / `t1_status` 仍为 `"frozen"`（`performance.py` L261–268）。

---

## 3. 实现与量化方法论风险及建议（R 类）

### R1【高 · 已修复】交易日历窗口不足，超过一年的历史出票 T+1 可能静默算错

- **原问题证据**：`backend/performance.py` L75–85 docstring 说明 fuyao `trading_days()` 仅返回“近一年（含今天）”；原 `next_trading_day` 有日历时直接取 `sorted(d for d in calendar if day < d <= today)[0]`；而原 `service.py` L23 `MAX_EXPORT_DAYS = 400`，`/picks` 也可查任意历史日。当 `day < min(calendar)` 时，`later[0]` 会直接落到日历最早那一天，把数月后的涨跌幅静默当成 `T+1`。
- **当前已落地修复**：
  1. `backend/service.py`：将 `MAX_EXPORT_DAYS` 改为 `365`（自然日），`export_csv()` 以当前业务日往前 `365` 自然日作为最早导出下界（`eff_start = max(start, earliest)`），与 fuyao 近一年交易日历窗口对齐；前端 `Page.tsx` 导出按钮提示同步更新为“近 1 年”；
  2. `backend/performance.py`：新增 `Performance.today()`，并在 `next_trading_day()` 中增加 `day >= min(calendar)` 判定，当查询日期早于日历起始日时不再误取日历首日，安全回退到本地已知交易日 / fail-closed；
  3. 已在 `tests/test_auction_surge.py` 补充对应单测，并同步更新 `docs/api-and-data.md` 与 `docs/algorithms-and-signals.md`。

### R2【高】回测 `shift(-1).over("symbol")` 在停牌日产生跨期 T+1 收益失真

- **证据**：`backend/enrich.py` L805–806 对原始日 K 直接计算 `pl.col("close").shift(-1).over("symbol")` 和 `pl.col("high").shift(-1).over("symbol")`，之后才在 L843 过滤 `volume > 0`。
- **风险**：
  - 若标的在 T+1 日停牌且 `kline_daily_enriched` 无该日记录，`shift(-1)` 会跨过整个停牌期，取复牌日（可能数周后）的收盘/最高价计入次日 `T+1` 与 `max_t1`；
  - 若停牌日有记录且 `volume == 0`、`close == prev_close`，则被计为 `t1 = 0%`，掩盖了买方次日无法卖出的流动性风险。
- **建议**：
  1. 回测构建 `next_close`/`next_high` 时同时记录 `next_date = pl.col("date").shift(-1).over("symbol")` 与 `next_vol = pl.col("volume").shift(-1).over("symbol")`，对照市场交易日序列校验 `next_date` 是否确为下一交易日且 `next_vol > 0`；
  2. 对无法在次日正常成交的样本做单独标记或按真实复牌首日单独统计，并在文档 §8.2 披露停牌处理假设。

### R3【高】回测中非 `normal` 股缺失概念字段 & 排序空值被丢弃

- **证据**：`backend/enrich.py` L887–915（`sym_gn` 仅从 `normal` 构建）与 L1115（`pl.col(sort_field).is_not_null()`）。
- **风险**：与实盘 `enrich_rows`（L648–662）及 `CompiledStrategy.rank`（`strategy.py` L379–384）行为直接冲突。用户若研究双创/北交/ST 概念策略，或按可空字段（如 `ma20_bias`、`rel_concept_open`）排序，回测会严重偏离实盘选股集合。
- **建议**：
  1. 回测概念统计仍仅用 `normal` 计算 `c_stats`，但 `sym_gn` 映射改由全量 `df`（而非 `normal`）与 `gn_pairs`、`c_stats` 做 join，使其与行业 `ind_agg` 和实盘保持一致；
  2. 回测排序去掉 `is_not_null()` 强过滤，改用 Polars `sort(..., nulls_last=True)`，与实盘置底语义完全对齐。

### R4【中 · 已确认】本地日 K 复权口径

- **证据**：`backend/enrich.py` L412–451、L814 与 `backend/performance.py` L193–220 均直接读取 TSP 本地 `kline_daily_enriched` / `kline_daily` 的 `open`/`high`/`low`/`close` 计算跨日比值，不额外做二次复权。
- **已确认口径**：复权口径**直接以 TSP 宿主本地存储数据是否复权为准**，扩展侧不做二次复权处理。
- **已落地更新**：已在 [algorithms-and-signals.md](algorithms-and-signals.md)（§2.2、§7.2、§8.2）与 [api-and-data.md](api-and-data.md)（§4.1）补充明确声明。

### R5【中】实盘日 K 特征未校验新鲜度且进程内缓存当天不失效

- **证据**：`backend/enrich.py` L400–407、L496–500、L728。只取 `date < target_date` 的最新目录，不校验它是否为上一交易日；缓存键为 `target_date`，写入后当天不再刷新。
- **风险**：若 09:20 预热时昨日盘后日 K 尚未下载，所有“昨日”特征会静默使用前日数据，且即使用户盘中补全了日 K，当日也不自动重读。
- **建议**：在 `market_summary` 增加 `kline_latest_date`，若落后于上一交易日则在 UI 告警且不写入 `_kline_cache`（或以最新日期分区名纳入缓存键）。

### R6【中】行业截面无最小有效股门槛

- **证据**：`backend/enrich.py` L615–620 未对行业有效股数量设下限。
- **风险**：仅含 1~3 只有效股的细分行业，其 `ind_open_avg` 几乎等于个股自身涨幅，导致 `rel_ind_open` 失真、`ind_rel_open` 退化为个股自身强弱，干扰默认策略与评分。
- **建议**：参考概念逻辑，对行业截面统一要求有效样本 `>= 5` 只（或可配置阈值），不足时行业截面字段置 `None`。

### R7【中】回测 `±8.5%` 过滤与多板块涨跌停幅度失配

- **证据**：`backend/enrich.py` L1044 `pl.col("auction_pct").is_between(-8.5, 8.5)`。
- **风险**：对 ST 股（±5%）起不到拦截一字板的作用；对创业板/科创板（±20%）和北交所（±30%）会误删大量正常可买的高低开标的；且即便主板 8.6%~9.5% 非涨停高开也被无差别剔除。
- **建议**：改按板块分档过滤（主板 ±9.5%、双创 ±19.0%、北交 ±28.5%、ST ±4.5%），或结合日内 `high != low`（或 `open != limit_up_price`）更精准识别一字板不可成交情形。

### R8【中】`prev_amp` 振幅分母与 A 股通用口径偏差

- **证据**：`backend/enrich.py` L482、L822 用 `(high - low) / close × 100`，而非 `(high - low) / pre_close × 100`。
- **复算验证**：若前收 10.00、当日涨停（低 10.00、高/收 11.00），通用振幅为 `10.00%`，代码算得 `9.09%`（低估 **9.1%**）；若跌停（高 10.00、低/收 9.00），代码算得 `11.11%`（高估 **11.1%**）。这会直接影响 `爆量分歧`（`>= 10%`）和低吸策略（`<= 6% / 7%`）边界。
- **建议**：确认业务是否刻意采用当日收盘作分母；若希望与看盘软件对齐，应将分母改为昨日之前一交易日收盘价 `c_prev1`（回测中为 `c2`），并在文档中保持透明说明。

### R9【中】T+0 间接换算依赖跨源昨收一致，未复用已存储的 `last_price`

- **证据**：`backend/performance.py` L51–64, L308 用 `(1 + pct_vs_prev) / (auction_price / pre_close_fuyao) - 1` 换算 T+0；`backend/store.py` L315, L343 在 `closes/<date>.parquet` 中已经落盘了 `last_price`，但 `read_closes()` 只读取 `["symbol", "pct"]`。
- **风险**：若当日实时行情或历史 `kline_daily` 兜底的昨收与 fuyao 竞价快照 `pre_close_price` 有微小差异（例如除权或数据源精度不同），`prev_close` 无法约掉，T+0 会产生偏差。
- **建议**：有 `auction_price` 且冻结/实时/日 K 有 `last_price` 时直接用 `last_price / auction_price - 1`，仅在缺 `auction_price` 时才用 `auction_pct` 间接换算。

### R10【中 · 方法论】IS/OOS 仅为时间二分，不构成严格样本外验证

- **证据**：`backend/strategy.py` L77 预设描述引用“232 日样本内外双优”，`backend/enrich.py` L1040 按 `all_dates[len // 2]` 对半切分。
- **风险**：在观察过完整 232 日后调参得到的策略，其后半段实质仍属于样本内，存在选择偏差与过拟合高估风险；前端标注“下半年 (样本外 OOS)”容易误导使用者。
- **建议**：文档 §8.1 明确声明 IS/OOS 仅代表前后半段稳定性对照；前端文案可微调为“前半段 / 后半段对比”，研发侧采用留出未来时段或滚动前推验证。

### R11【中】历史快照重算存在行业/概念归属漂移

- **证据**：`backend/service.py` L47–64 与 `backend/enrich.py` L518–520。
- **风险**：同花顺概念与行业表随时间更新，事后切换历史日期重算策略时，新加入某热点概念的股票会被事后归入该概念，与实盘当日所见截面不一致。
- **建议**：在原文档 §3 与 §8.2 同时补充说明；若需历史严格可复现，可将每日增强核心字段或当日行业/概念映射快照持久化。

### R12【低】`contains_any` 纯分隔符校验漏洞及实盘/回测语义反转

- **证据**：`backend/strategy.py` L220 仅检查 `value.strip()` 非空，输入 `","` 可通过校验；随后实盘 L309/L322 得 `tokens = []` 返回 **`False`（全拒）**，而回测 `enrich.py` L1095–1099 因 `if toks:` 为假直接**跳过条件（全放行）**。
- **建议**：在 `validate_strategy` 中对 `contains_any` 额外校验按 `[,，|]` 切分后至少包含 1 个非空词元，并在回测 `not toks` 时显式 `expr = expr & pl.lit(False)`。

### R13【低 · 设计观察】`alpha_score` 对风控场景存在叠加扣分

- **证据**：`backend/enrich.py` L277–283。脚本复算：`auction_pct=1.0, auction_delta_pct=-1.0` 时同时触发演变 `−14` 与 `竞价强转弱` 风控 `−6`（叠加 `−20`，最终 `27.5`）；`auction_pct=6.0` 无板块数据时同时触发溢价兜底 `−12` 与 `追高警示` `−6`（最终 `32.0`）。
- **建议**：确认该叠加惩罚是否符合策略意图；若是刻意设计，在 §5.1 写明“与前述因子叠加扣分”；若非刻意，可将已单列扣分的演变项从统一 `-6` 中去重。

### R14【低】概念噪声关键词 `ST` 子串匹配误删正常概念

- **证据**：`backend/enrich.py` L36、L363 采用 `any(k in c for k in _CONCEPT_NOISE_KW)`。已验证 `BEST芯片`、`MSTAR` 等含英文 `ST` 子串的概念会被误过滤。
- **建议**：对英文缩写 `ST` 改为前缀/正则词边界匹配（例如 `^ST|[^A-Za-z]ST(?![A-Za-z])`），避免误伤正常英文缩写题材。

### R15【低】无日历走本地已知交易日时缺少跨工作日缺口保护

- **证据**：`backend/performance.py` L247–249 直接取 `known_trading_days()` 中首个大于 `day` 的日期，未像 L252–256 那样校验中间是否存在未记录的工作日。
- **建议**：若 `later[0]` 与 `day` 之间存在缺失的工作日且无日历佐证，同样 fail-closed 返回 `None`。

### R16【低】领涨概念并列时的字典序取舍实盘与回测相反

- **证据**：实盘 `enrich.py` L650–653 用 `max(..., key=(avg, strong_n, c))` 取字典序最大；回测 L903–909 按 `concept` 升序取 `.first()` 得字典序最小。
- **建议**：统一为按概念名升序取第一个（或统一降序），消除确定性细微偏差。

### R17【低】评分区间文案与回测字段命名歧义

- **证据**：
  - `frontend/src/Page.tsx` L136、`backend/enrich.py` L214 均写“0~100”，实际 `compute_alpha_score`（L284）限幅为 `[10.0, 98.0]`；
  - `POST /strategies/backtest` 支持传入 `days`（限幅 `30~500`），但响应字段名固定为 `d232`（`enrich.py` L1167），当传入 `days=500` 或 `days=60` 时名称具有误导性，且 `d120` 在样本不足 120 日时等同于全样本。
- **建议**：文案统一改为 `10~98`；回测响应可补充 `full` 别名或 `window_ranges` 元数据字段（保留 `d232` 向后兼容）。

### R18【低 · 待业务确认】“首板弱转强”命名与实际条件语义偏差

- **证据**：`backend/enrich.py` L122–129 条件为昨日首板涨停（`prev_limit_ups == 1`）、今日竞价 `0%~5.5%`、昨换手 `2%~18%`、近 20 日涨幅 `< 35%`、非竞价强转弱。
- **说明**：市场惯常称“首板弱转强”多针对前一日烂板/炸板/分歧放量后次日高开转强；当前条件对昨日形态无分歧要求（封死一字或普通实体首板高开均可命中），更接近“首板正常高开晋级”。
- **建议**：由业务/策略方确认是调整名称还是补充昨日烂板/分歧条件；文档侧继续如实陈述源码规则。

---

## 4. 分优先级落地建议

| 优先级 | 类别 | 建议动作 | 对应编号 |
|---|---|---|---|
| **P0** | 文档修正（**已完成**） | 已修正回测支持字段数量（32 → 33）并列出 13 个跳过字段；已补全排序空值与非 `normal` 股概念差异 | D1–D2（已修） |
| **P1** | 文档完善（**已完成**） | 已补全 §1.1 百分比公式 `× 100`、除权日等价前提、回测 `alpha_score` 无兜底差异、持久化/重算漂移、行业无样本门槛、舍入与 `valid_trade` 差异及近似过滤说明 | D3–D8（已修） |
| **P1** | 代码修复（高优） | 修复 `next_trading_day` 早于日历首日的 T+1 错位（R1，**已修复**）、回测停牌跨期 `shift(-1)` 失真（R2）、回测非 `normal` 概念与排序空值丢弃不一致（R3） | R1（已修）、R2、R3 |
| **P2** | 文档细化（**已完成**） | 已补齐其余措辞、证据等级标注、中位数与信号统计口径、补全 §5.2 案例输入 | D9–D18（已修） |
| **P2** | 代码优化与业务确认 | 确认 `prev_amp` 分母（R8）、叠加扣分（R13）与首板弱转强定义（R18）；按需改进日 K 新鲜度校验、小样本行业门槛、多板块涨跌停过滤、`contains_any` 校验与 `ST` 正则匹配（R4 已确认口径并写入文档） | R5–R18 |

---

## 5. 本次审查验证记录

| 验证项 | 验证手段 | 实际结果 |
|---|---|---|
| `ALL_FIELDS` / 文本字段 / 噪声关键词计数 | Python AST 静态解析 `fields.py`、`enrich.py` | 46 / 6 / 27，与原文档一致 |
| `BACKTEST_SUPPORTED_FIELDS` 计数与差集 | Python AST 静态解析 `enrich.py` L42–52 | 实际 **33** 个（原文档误写 32），差集 13 个字段 |
| 原文档全部源码行号引用 | Python 正则提取并核对目标文件行数与具体行内容 | 全部行号均在合法范围内且指向对应逻辑 |
| §5.2 评分案例与叠加扣分复算 | AST 抽取 `compute_signals` / `compute_alpha_score` 执行 | 补 `auction_pct=-0.5` 得 `88.6`（命中 `竞价弱转强`、`强势补涨`）；叠加扣分用例得 `27.5` / `32.0` |
| `ST` 子串误删、偶数中位数、`contains_any` 纯分隔符、`prev_amp` 涨跌停偏差 | Python 脚本边界复算 | 全部复现并确认（`BEST芯片`/`MSTAR` 误删；上中位数 `3.0`；`","` 实盘 `False`；涨停低估 `9.1%`/跌停高估 `11.1%`） |
| 后端 `pytest` 单元测试 | 未运行 | 沙箱无 `polars` 且无法导入工作区外 TSP 宿主 `app.*` 模块 |
