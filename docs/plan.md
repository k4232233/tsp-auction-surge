> **[历史归档说明]** 本文档为项目立项初期的原始开发计划（L2 宿主内嵌方案，v2 草案），仅作历史需求与设计演进参考。
>
> 当前系统已演进为独立的 `tick-extension-package` v1 扩展包（`extension.yaml` `version: 1.2.0`），并完成了以下架构与业务升级：
> - **工程形态**：由原计划的宿主内嵌路径（`backend/app/custom/auction_surge/`）独立为外部扩展包，接口前缀变更为 `/api/extensions/custom.auction_surge/*`，数据路径位于 `data/user_data/extensions/auction_surge/`。
> - **扫描与增强**：新增 `09:20:10` 不可撤单基线采集，扫描触发调整为 `09:25:10`，扫描模式由“边取边筛”调整为“全量拉取 → 行业+概念双轨截面增强 → 统一筛选排序”。
> - **策略与回测**：预设策略升级为 8 套实证预设（含 V2 中位主线广度精选与双龙头策略），内置 63 个字段、13 项非互斥盘前信号、`alpha_score` 综合评分、V2 多维板块强度与 Polars 向量化本地历史回测。
>
> 最新实现请以 [design.md](design.md)、[algorithms-and-signals.md](algorithms-and-signals.md)、[api-and-data.md](api-and-data.md) 和 [operations-and-testing.md](operations-and-testing.md) 为准。

---

# 【竞价异动】扩展页 开发计划（v2，待确认）

## 0. 依据
- 需求：`需求.md`；策略：`Desktop/策略.md`；指南：`docs/secondary-development.md`（L2：只用 `backend/app/custom/` + `frontend/src/custom/`，不改核心）。
- 数据源：fuyao `GET /api/a-share/auction/snapshot`（`thscodes` ≤100/次，`stage=final|live`）。配额不限。
- 返回字段（全部可用于策略条件）：`thscode ticker name auction_price auction_pct auction_volume auction_amount auction_unmatched auction_turnover_pct auction_yesterday_ratio_pct auction_volume_ratio pre_close_price open_price last_price float_market_cap`。
- 实时涨跌：复用扩展公开契约 `CoreMarketAccess.get_realtime_stocks()`（按当前实时数据源返回全市场 `last_price / prev_close / open`，已适配 fuyao）。
- 仓库已有 `custom/auction_scan`（ExtCollector 示例）。本页**新建独立扩展 `auction_surge`**，不改它。

## 1. 命名与目录
| 层 | 路径 |
|---|---|
| 后端 | `backend/app/custom/auction_surge/`（`__init__.py` 注册；`client.py` `store.py` `strategy.py` `scanner.py` `performance.py` `scheduler.py` `api.py`） |
| 前端 | `frontend/src/custom/auction-surge/`（`extension.tsx` 路由+导航；`Page.tsx`；`StrategyEditor.tsx`；`ResultTable.tsx`；`api.ts`） |
| 数据 | `data/auction_surge/` 下：`snapshots/date=YYYY-MM-DD.parquet`（9:25 全标的竞价快照）、`closes/date=YYYY-MM-DD.parquet`（15:05 全市场收盘冻结）、`picks/date=YYYY-MM-DD.json`（当日出票记录）、`strategies.json`、`settings.json` |
| 测试 | `backend/tests/test_auction_surge_*.py`、前端 `*.test.tsx` |

## 2. 后端
### 2.1 取数与出票速度（重点）
目标：fuyao 返回 `data_status=ready` 后 **3 秒内出票**。每次扫描在 meta 里记录 取数 / 筛选 / 落盘 三段耗时，便于核对。

| 环节 | 做法 |
|---|---|
| 预热 | 09:20 预先载入全标的 `thscode` 列表并切好 ~56 批（每批 100），建好 HTTP 连接池；9:25 不再做准备工作。 |
| 触发 | 09:25:00 开始，`stage=final`；`data_status != ready` 则每 1s 轮询，09:30 前放弃（不取 9:25–9:30 数据）。 |
| 并发 | 配额不限，用 16 路并发；单批超时 5s，失败立即重试 1 次，仍失败记 `partial_errors`，不拖住整体。 |
| 边取边筛 | 每批返回后立刻对本批做行级过滤（条件全是逐行判断），全部返回后只对命中结果排序，所以筛选耗时约等于 0。 |
| 先出票后落盘 | 命中名单先写 `picks` 并通知前端；全量快照 parquet 放到后台线程写，不占出票时间。 |
| 前端拿结果 | 9:25 前后页面每 2s 轮询扫描状态（复用 `lib/api.ts` + TanStack Query），完成即刷新；其余时间不轮询。 |

- 全标的列表复用已有 instruments / `get_name_map`，不另造。
- fuyao 调用写在扩展自己的 `client.py`（经 `custom_sources` 拿 provider，同 `auction_benchmark` 做法），不改 fuyao 插件。

### 2.2 快照
- 每天一份全标的、全字段快照，原样存，**不做任何过滤**（ST、北交所、科创板都存），过滤只在选股时做。
- 快照不可变；手动「重扫」需显式 `force`。
- 附 `meta`：时间戳、`auction_phase`、`data_status`、条数、失败批次、三段耗时。

### 2.3 策略引擎（自定义）
- 策略 = `{id, name, base_filters, conditions[], sort}`。
- 条件 = `字段 + 运算符(>,>=,<,<=,between,=,!=,contains,not_contains,startswith,not_startswith) + 值`，多条 AND；字段来自上述 15 个返回字段（+ 派生 `auction_unmatched*auction_price`）。
- **不执行任意表达式字符串**（避免 eval）：`!name.includes('ST')` 用结构化运算符表达；排序支持「字段」或「两字段相乘」，升/降序。
- 基础过滤（策略.md 一）做成开关：剔除 ST、有效成交、流通市值 20~200 亿、剔除 688/8/4。
- 预设 3 个策略（标准强势异动 默认 / 超强抢筹接力 / 温和低吸潜伏），数值照策略.md；用户可复制、改、删；预设可「恢复默认」。
- 单位：`auction_amount`、`float_market_cap` 按接口为元；UI 显示万/亿，存原值。

### 2.4 调度（页面自管）
- 开关和时间都放在「竞价异动」页顶部，存 `settings.json`；默认关。
- 后端用扩展启动钩子注册一个交易日定时任务（09:20 预热、09:25 扫描、15:05 冻结收盘），非交易日跳过（用现有交易日历）。
- 不走「数据」页的扩展数据拉取（ExtCollector）：那条路会多一层通用表，并且开关要去「数据」页配，出票也会慢一点。
- 手动执行：页面按钮随时可点；9:25 之后点击取的仍是 `stage=final` 终态，标注采集时间。

### 2.5 选股（只出当前选中策略）
- 页面上「当前选中」的策略就是出票策略。9:25 扫描只按它筛，结果写 `picks/date=...json`，同时存下当时的策略定义副本，作为当天的**正式出票记录**，之后改策略也不变。
- 切换日期或策略查看历史：直接用那天的全量快照现场重筛（毫秒级），标注「按当前策略重算」，与正式出票记录区分显示。

### 2.6 涨跌统计
都用实时行情，盘中实时变；**15:05 后冻结并存盘**，之后只读存盘值。

| 列 | 算法 | 说明 |
|---|---|---|
| T+0 | 出票日 `last_price / auction_price - 1`（正式开盘后相对竞价价） | 出票日盘中实时变，15:05 冻结 |
| T+1 | 次一交易日 `last_price / prev_close - 1`（`prev_close` 即 T+0 收盘价） | 次日盘中实时变，15:05 冻结；次日未开盘显示 `-` |
| 总盈亏 | `(1+T+0) × (1+T+1) - 1`（= T+1 现价 / 竞价价 - 1） | T+1 为 `-` 时等于 T+0 |

- 冻结方式：每个交易日 15:05 调一次 `get_realtime_stocks()`，把**全市场**收盘价存 `closes/date=...parquet`。这样任何日期、任何策略重筛出的标的都能算出 T+0 / T+1，不用逐只补数。
- 盘中实时：只从全市场实时结果里按代码挑出名单内标的；后端缓存 10s，避免多次打开页面重复全量拉取。
- 停牌、无值、取数失败一律 `-`，不伪造。

### 2.7 API（`/api/auction-surge/*`）
| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/dates` | 有快照的日期列表 |
| GET | `/picks?date=&strategy=` | 名单 + T+0 / T+1 / 总盈亏（正式出票或现场重算） |
| GET | `/scan/status` | 当日扫描进度与耗时 |
| POST | `/scan` | 手动执行（可 `force`） |
| GET/PUT | `/settings` | 定时开关、当前选中策略 |
| GET/POST/PUT/DELETE | `/strategies` | 策略 CRUD |
| GET | `/fields` | 字段元数据（label/单位/类型） |
| GET | `/export.csv?from=&to=&strategy=` | 统计数据导出 |

## 3. 前端
- 路由 `/auction-surge`，导航「竞价异动」；`React.lazy` 页面。
- 顶部：日期选择 ← → ｜ 策略切换 ｜ 定时开关 ｜ 手动扫描 ｜ 导出 CSV。
- 名单表列：代码 名称 竞价涨幅 竞价额 昨比 量比 换手 未匹配 流通市值 ｜ **T+0** **T+1** **总盈亏**（缺失 `-`）；涨红跌绿；可排序；点击行 `openStockPreview`。
- 顶部统计：命中数、T+0 / T+1 / 总盈亏 的胜率与均值；出票耗时。
- 策略编辑器：基础过滤开关 + 条件行（字段/运算符/值）+ 排序 + 预览命中数 + 保存/另存/恢复预设。
- 请求统一走 `lib/api.ts`，查询键进 `queryKeys.ts`，不自造缓存。

## 4. 导出与分享
| 内容 | 方式 |
|---|---|
| 扩展页 + 筛选策略 | 打成现有「外部后端扩展包 + 配套 Page Pack」ZIP（`docs/extension-packages.md`），包内带 `strategies.json`；对方在「设置 → 导入与备份」安装即可用 |
| 统计数据 | 按日期区间 + 策略导出 CSV（UTF-8 BOM，Excel 直接打开），含字段值、T+0、T+1、总盈亏 |

## 5. 测试与验证
- 后端：策略引擎（各运算符/边界/空值）、分批与部分失败、边取边筛结果与整表筛一致、快照不可变、T+0/T+1/总盈亏 计算与 `-`、15:05 冻结、非交易日、调度开关；全部 mock fuyao，不打真实 API。
- 性能：用 5600 条模拟数据测筛选+排序耗时（目标 < 50ms）。
- 前端：策略编辑器、`-` 展示、日期切换、CSV 导出。
- 手动：真实 key 跑一天 9:25，看 meta 里的三段耗时。
- 只跑相关测试：`pytest backend/tests/test_auction_surge_*.py`、`npm test -- auction-surge`、lint/类型检查。

## 6. 里程碑
1. 后端：client + 快照 + 策略引擎 + API（含测试）
2. 调度（预热/扫描/冻结）+ 涨跌统计
3. 前端页面 + 策略编辑器
4. 扩展包打包 + CSV 导出
5. 联调、文档（`docs/` 补一页）

## 7. 已确认
1. T+0 / T+1 各用当天实时涨跌，15:05 冻结；加「总盈亏」列（复利合计）。
2. 快照存全标的，选股时过滤；按 §2.1 保证出票速度。
3. 调度放在本页自管。
4. 只出当前选中策略。
5. 扩展页 + 策略打扩展包分享；统计数据导出 CSV。
6. 配额不限。
