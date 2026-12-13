# 竞价异动扩展 · 系统架构与设计总览

> **文档范围**：面向开发、维护与策略研究人员，基于当前代码实现（`extension.yaml` `version: 1.2.0`）梳理「竞价异动（`custom.auction_surge`）」TSP 独立扩展的系统架构、核心业务流程、模块边界、前端交互与演进现状。
>
> **专项文档索引**：
> - 用户视角策略与自定义字段手册（无代码，直接上手）：[user-strategy-guide.md](user-strategy-guide.md)
> - 算法、评分、13 项信号、预设策略、盈亏口径与历史回测：[algorithms-and-signals.md](algorithms-and-signals.md)
> - HTTP API 契约、数据模型、存储格式与配置说明：[api-and-data.md](api-and-data.md)
> - 开发、打包、调度运维、测试矩阵与排障手册：[operations-and-testing.md](operations-and-testing.md)
> - 竞价截面统计 V2 升级方案与 232 日实证定版记录：[sector-strength-v2-plan.md](sector-strength-v2-plan.md)
> - 初始开发计划（历史归档）：[plan.md](plan.md)

---

## 1. 系统定位与核心能力

**当前实现**（`extension.yaml` L1–15、`backend/__init__.py` L1–57、`frontend/src/extension.tsx` L1–60）：

「竞价异动」是 Tick Stock Panel（TSP）的独立扩展包（`tick-extension-package` v1，扩展 ID `custom.auction_surge`，要求宿主 `requires_app: '>=0.4.3'`、`requires_python: '>=3.11'`）。安装并重启 TSP 后端后，在侧栏新增「竞价异动」页面（路由 `/auction-surge`，图标 `Zap`）。

系统在一个交易日内完成以下闭环：
1. **09:19:30 盘前预热**：错开 9:20 节点提前加载 A 股正股全市场代码表，并预热 TSP 本地历史日 K（`kline_daily_enriched`）、同花顺行业（`ext_hy_ths`）与细分题材概念（`ext_gn_ths`）内存缓存（`backend/scheduler.py` L84–90、`backend/scanner.py` L87–105）。
2. **09:20:10 不可撤单基线采集**：在 `09:20:10`–`09:21:00` 窗口内拉取 fuyao `stage=live` 快照（过窗不补采，避免以晚间盘口冒充 9:20 基线），记录每只股票 9:20 时的竞价涨幅与竞价额，供 9:25 计算演变指标 `auction_delta_pct` 与 `auction_amt_mult`（`backend/scheduler.py` L92–98、`backend/scanner.py` L107–128）。
3. **09:25:10 终态扫描与双轨增强出票**：以沪深混合探针轮询 `stage=final` 终态就绪后，16 路并发拉取全市场快照，执行零网络本地增强（全市场 9:25 情绪门控、行业+概念双轨截面、历史日 K 形态与龙头动量、13 项非互斥盘前信号、`alpha_score` 综合分），按当前选中策略过滤排序并写出正式出票记录，随后异步/顺序落盘全量 Parquet 快照（`backend/scanner.py`、`backend/enrich.py`）。
4. **盘中实时追踪与 15:05 收盘冻结**：通过 `CoreMarketAccess.get_realtime_stocks()` 实时追踪 T+0 / T+1 / 总盈亏（10 秒缓存），15:05 自动冻结全市场收盘价，历史缺失时以本地 `kline_daily` 日 K 兜底（`backend/performance.py` L100–315）。
5. **策略编辑、预览、本地回测与分享**：支持结构化多条件策略 CRUD、历史快照毫秒级重算、Polars 向量化 120/232 日样本内外（IS/OOS）历史回测、CSV 导出与一键打包含策略的扩展分享包（`backend/api.py`、`backend/enrich.py` L736–1170、`backend/share.py`）。

---

## 2. 总体架构与模块地图

### 2.1 架构分层图

```mermaid
flowchart TB
    subgraph Host["TSP 宿主进程 (app.* / Page Pack Host)"]
        UIHost["前端宿主 (ctx.api / ctx.ui)"]
        FastAPI["FastAPI 应用 (BackendExtensionRegistrar)"]
        Market["CoreMarketAccess (实时行情)"]
        FuyaoPlugin["fuyao 插件 (FuyaoClient / 交易日历)"]
        LocalData[("TSP 本地数据\nkline_daily / kline_daily_enriched\next_hy_ths / ext_gn_ths / instruments")]
    end

    subgraph Frontend["前端 Page Pack (frontend/src/)"]
        Entry["extension.tsx\n(.tsp-as 作用域 + React Query)"]
        Page["Page.tsx\n(情绪条 / KPI / 明细表 / 列定制)"]
        Editor["StrategyEditor.tsx\n(策略编辑 / 预览 / 回测面板)"]
        Cal["CalendarDatePicker.tsx"]
        Client["client.ts + host/bridge.ts"]
        Entry --> Page
        Page --> Editor
        Page --> Cal
        Page --> Client
        Editor --> Client
    end

    subgraph Backend["后端扩展 (backend/)"]
        ExtInit["extension.py -> __init__.py\n(setup / startup)"]
        API["api.py\n(/api/extensions/custom.auction_surge/*)"]
        Svc["service.py\n(AuctionSurgeService 门面)"]
        Sched["scheduler.py\n(1s 节拍 + SQLite 单实例租约)"]
        Scan["scanner.py\n(探针就绪 + 并发拉取 + 增强出票)"]
        Fuyao["fuyao_auction.py\n(16路并发 + 1002二分隔离)"]
        Enrich["enrich.py\n(LocalEnricher 双轨增强 + 回测)"]
        Strat["strategy.py + fields.py\n(54字段元数据 + 校验编译 + 5预设)"]
        Perf["performance.py\n(T+0/T+1/总盈亏 + 收盘冻结)"]
        Store["store.py\n(原子写入 + Parquet/JSON + 缓存)"]
        Share["share.py\n(运行时打包分享 ZIP)"]
    end

    ExtStorage[("扩展用户数据\ndata/user_data/extensions/auction_surge/")]

    UIHost <--> Entry
    Client -- "ctx.api.extensionRequest" --> FastAPI
    FastAPI --> API
    ExtInit --> API
    ExtInit --> Svc
    API --> Svc
    API --> Share
    Svc --> Sched
    Svc --> Scan
    Svc --> Enrich
    Svc --> Perf
    Svc --> Store
    Sched --> Scan
    Sched --> Perf
    Scan --> Fuyao
    Scan --> Enrich
    Scan --> Strat
    Scan --> Store
    Fuyao --> FuyaoPlugin
    Enrich --> LocalData
    Perf --> Market
    Perf --> FuyaoPlugin
    Perf --> LocalData
    Store <--> ExtStorage
```

### 2.2 代码目录与职责清单

**当前实现**（通过仓库文件盘点与源码核验确认）：

| 层级 | 文件路径 | 核心职责 |
|---|---|---|
| 扩展清单 | `extension.yaml` | 扩展 ID `custom.auction_surge`、版本 `1.2.0`、入口声明与宿主版本约束 |
| 后端入口 | `backend/extension.py`、`backend/__init__.py` | 转发 `EXTENSION_ID`、`EXTENSION_API_VERSION`、`setup()`、`startup()`；初始化服务与 `atexit` 释放调度租约 |
| 路由层 | `backend/api.py` | 挂载 `/api/extensions/custom.auction_surge/*` 共 16 个 HTTP 端点及 Pydantic 入参校验 |
| 服务门面 | `backend/service.py` | 协调存储、增强、扫描、收益统计与调度；维护 6 槽位增强快照缓存、官方/重算合并逻辑与 CSV 导出 |
| 调度器 | `backend/scheduler.py` | 单实例守护线程（SQLite `scheduler.lock` 排他锁），交易日 1s 节拍触发 09:19:30 / 09:20:10 / 09:25:10 / 15:05:00 任务 |
| 扫描器 | `backend/scanner.py` | 代码表与本地特征预热、9:20 基线采集、终态探针等待、全量拉取→增强→出票→落盘流程及状态机 |
| 行情客户端 | `backend/fuyao_auction.py` | 复用 fuyao 插件 `FuyaoClient` 访问 `/api/a-share/auction/snapshot`；每批 100 只、16 路并发、超时 5s、错误码 `1002` 二分隔离坏代码 |
| 增强与回测 | `backend/enrich.py` | 零网络读取 TSP 本地日 K/行业/概念表，计算双轨共振、13 项盘前信号、`alpha_score` 及 Polars 向量化回测 |
| 字段与策略 | `backend/fields.py`、`backend/strategy.py` | 63 个字段元数据（含 12 个 V2 多维板块强度字段与 5 个情绪/龙头字段）与万元输入缩放、结构化条件校验/编译/排序、8 套实证预设策略 |
| 收益统计 | `backend/performance.py` | T+0 / T+1 / 总盈亏计算、10s 实时行情缓存、15:05 全市场收盘冻结、日 K 兜底及交易日历推断 |
| 存储层 | `backend/store.py` | `data/user_data/extensions/auction_surge/` 原子读写（`mkstemp` + `os.replace`）、策略 v1→v3 自动迁移、LRU 快照缓存 |
| 打包与分享 | `backend/share.py`、`scripts/build_package.py` | 运行时导出带当前策略的分享 ZIP；离线构建前端并打发行包（含 TSP 预检） |
| 前端页面 | `frontend/src/extension.tsx`、`Page.tsx`、`StrategyEditor.tsx`、`CalendarDatePicker.tsx`、`client.ts` | Page Pack v1 挂载（`.tsp-as` 隔离样式）、Kurumi Noir Pro 界面、情绪/领涨/信号快筛、自定义列持久化、策略编辑与回测弹窗 |
| 宿主桥接副本 | `frontend/src/host/bridge.ts`、`format.ts`、`Modal.tsx`、`PageHeader.tsx` | 宿主 `ctx.api.extensionRequest` / `ctx.ui.openStockPreview` 封装及最小 UI/格式化副本 |
| 自动化测试 | `tests/test_auction_surge.py`、`frontend/src/*.test.*` | 38 个后端 pytest 用例 + 16 个前端 Vitest 用例 |

---

## 3. 端到端核心流程

### 3.1 盘前扫描与出票时序

**当前实现**（`backend/scheduler.py` L26–33、L77–126；`backend/scanner.py` L87–300）：

```mermaid
sequenceDiagram
    participant Sch as AuctionSurgeScheduler
    participant Scn as AuctionScanner
    participant Fy as AuctionFetcher (fuyao)
    participant Enr as LocalEnricher (TSP本地)
    participant St as AuctionSurgeStore

    Note over Sch: 交易日且 auto_enabled=true
    Sch->>Scn: 09:19:30 preload_universe()
    Scn->>Fy: snapshot_all() 过滤 A 股正股
    Scn->>Enr: preload(today) 预热行业/概念/25日日K

    Sch->>Scn: 09:20:10 capture_baseline_920()
    Scn->>Fy: fetch_all(stage="live") 16路并发
    Note over Scn: 内存暂存 {thscode: (pct_920, amt_920)}

    Sch->>Scn: 09:25:10 run(trigger="auto", wait_until=09:30)
    loop 每 1.0s 探测直到 data_status ∈ {ready, final} 且日期=今日
        Scn->>Fy: probe(沪深混合100只, stage="final")
    end
    Scn->>Fy: fetch_all(剩余代码, stage="final") 16路并发
    Note over Scn: 合并全部行情行并按 thscode 去重
    Scn->>Enr: enrich_rows(rows, trade_date, baseline_920)
    Note over Enr: 计算 9:20演变 / 日K形态 / 行业+概念双轨截面 / 12信号 / alpha_score
    Scn->>Scn: compiled_strategy.run(enriched_rows) 过滤+排序+截断
    Scn->>St: write_picks(trade_date, record) + cache_snapshot()
    Note over Scn: 状态置为 done/partial (此时前端即可拿到出票名单)
    Scn->>St: write_snapshot(trade_date, enriched_rows, meta) 落盘 Parquet

    Note over Sch: 15:05:00 ~ 20:00:00 (失败每60s重试)
    Sch->>St: Performance.freeze(today) -> closes/<date>.parquet
```

> **实现与旧文档的重要差异（当前实现 vs 早期设计）**：
> - 早期 `docs/design.md` 与 `docs/plan.md` 曾设计为“09:25:00 触发、每批返回立即按策略过滤（边取边筛）”。
> - **当前实现**调整为：自动扫描在 **09:25:10** 触发（`scheduler.py` L29）；并且由于 v1.1.0 引入了全市场/行业/概念 9:25 截面统计（截尾均值、相对折溢价、`alpha_score`），扫描器改为先并发拉齐并去重全市场行，再统一调用 `LocalEnricher.enrich_rows()` 完成全市场截面增强，随后执行 `compiled.run(enriched_rows)` 筛选出票（`scanner.py` L222–251）。注：`backend/strategy.py` 顶部的模块注释仍保留“边取边筛”的旧表述，以 `scanner.py` 实际执行链路为准。

### 3.2 正式出票 vs 历史快照重算

**当前实现**（`backend/service.py` L93–167）：

- 每次扫描写出 `picks/<date>.json`，内含当时选中策略的完整定义副本、命中标的列表及 `partial` 标记（是否有批次拉取失败）。
- 当查询 `GET /picks?date=YYYY-MM-DD&strategy_id=...` 时：
  - 若当日存在正式出票记录、策略 ID 一致且未传 `recompute=true`，返回 `source="official"`（`official=true`）。历史正式出票记录保留原出票名单、名次与已有基础字段；缺少的新版增强字段（如 `alpha_score`、V2 多维板块强度及情绪/龙头字段）由当日增强快照按 `thscode` 补齐；**`signals` / `signal_tags` 始终以当前规则对当日快照重算的结果为准**（无快照兜底时自动过滤已下线标签），确保表格标签与顶部 9:25 情绪条一致（`service.py` L24–41、L126–152）。
  - 否则，若存在当日快照，使用指定策略现场编译并重算，返回 `source="recomputed"`；若无快照，返回空列表与 `source="no_snapshot"`（`service.py` L153–160）。

---

## 4. 前端交互架构与能力边界

**当前实现**（`frontend/src/extension.tsx`、`Page.tsx`、`StrategyEditor.tsx`、`CalendarDatePicker.tsx`）：

1. **样式与运行隔离**：
   - 前端构建为单文件 ES Module（`frontend/dist/extension.mjs`），通过 `mount(el, ctx)` 挂载独立的 React 18 Root 与 `QueryClient`（`extension.tsx` L33–51）。
   - 样式内联注入 `<style id="tsp-auction-surge-style">`，所有样式限定在 `.tsp-as` 容器作用域内，不污染宿主样式；不发送系统弹窗通知。
2. **智能轮询策略**（`Page.tsx` L327–343）：
   - `/scan/status`：扫描忙碌（`busy=true`）时每 **1s** 轮询；开启自动扫描且当前北京时间处于 `09:20`–`09:31` 时每 **3s** 轮询；其余时段停止轮询。
   - `/picks`：当 `perf.t0_status === 'live'` 或 `perf.t1_status === 'live'` 时每 **15s** 轮询；已收盘/无实时数据时停止轮询。
3. **9:25 市场情绪条与多维快筛**（`Page.tsx` L933–1065）：
   - 市场环境分档：红盘率 `>= 55%` 显示「偏暖」、`38% <= 红盘率 < 55%` 显示「震荡」、`< 38%` 显示「偏冷 · 注意控仓」（`Page.tsx` L941–945）。
   - 展示全市场中位涨幅、红盘率、全市场「首板弱转强」与「断板反包」家数、领涨概念 Top 3 与领涨行业 Top 3（点击芯片可切换关键词筛选）。
   - 信号快筛条按当前出票名单中的实际命中情况统计并支持一键过滤；表格行内将风控警示置顶，最多直接显示 3 个信号徽章，超出部分折叠为 `+N`（悬停展示全部，`Page.tsx` L289–295、L1352–1396）。
4. **自定义列与快捷交互**（`Page.tsx` L36–37、L167–220、L907–918）：
   - 共提供 38 个可开关的中间指标列（默认显示 9 列：领涨概念、综合分、竞价涨幅、相对概念、9:20→9:25、竞价额、竞价量比、未匹配额、昨涨/板；其余含 12 个 V2 多维板块强度与中位相对可选列、5 个情绪/龙头可选列），用户勾选状态持久化在浏览器 `localStorage` 键 `tsp-as-visible-cols-v4`。
   - 支持快捷排序分段器（默认序 / 综合分 / 竞价涨幅 / 相对概念 / 相对行业 / T+0 / 总盈亏）、`/` 快捷键聚焦搜索框、`Esc` 清空或关闭浮层、点击任意行调用 `ctx.ui.openStockPreview`（旧宿主不支持时静默返回 `false`）。
   - 顶部「分享扩展包」按钮通过 `SHOW_SHARE_PACKAGE_BTN = false` 默认隐藏不渲染（保留后端 `GET /share/package` 接口与前端调用封装，需要时将开关置 `true` 即可恢复）。
5. **策略编辑与内置回测弹窗**（`StrategyEditor.tsx`）：
   - 金额类 5 个字段编辑时按**万元**展示，提交/预览/回测前换算回**元**；基础过滤的流通市值区间按**亿**输入、按**元**存储。
   - 支持「预览命中」「历史回测（120 日 / 近 1 年，IS/OOS 拆分表）」「恢复默认（仅预设）」「另存为」「删除」「保存」。

---

## 5. 与 TSP 宿主的依赖边界

**当前实现**（`backend/__init__.py`、`backend/fuyao_auction.py`、`backend/performance.py`、`backend/enrich.py`、`frontend/src/host/bridge.ts`）：

| 依赖项 | 位置 | 用途 | 缺失/变更时行为 |
|---|---|---|---|
| `app.extensions` & `CoreMarketAccess` | `backend/__init__.py`、`performance.py` | 扩展注册契约与全市场实时行情 `get_realtime_stocks()` | 启动或实时行情失败时记录日志并返回 `error` 状态 |
| `app.plugins.fuyao` (`FuyaoClient._get` / `availability` / `get_api_key`) | `backend/fuyao_auction.py` | 复用认证与信封解包访问 `/api/a-share/auction/snapshot` | **fail-closed**：未加载插件或未配 API Key 时拒绝扫描，不切换其他数据源 |
| `app.data_providers.custom`、`app.services.trading_day`、`app.market_time` | `performance.py`、`scheduler.py`、`scanner.py` | 交易日历、交易日判断、北京时间 `cn_now` / `CN_TZ` | 日历不可用时退回本地已知交易日并在跨工作日缺口时 fail-closed；`is_trading_day` 异常时按工作日近似 |
| 本地目录 `kline_daily_enriched`、`ext_data/ext_hy_ths`、`ext_data/ext_gn_ths`、`instruments/instruments.parquet` | `backend/enrich.py` | 双轨增强、日 K 形态特征与历史回测 | **平滑降级**：任一本地数据缺失时对应字段置 `None`/空串，不阻断 9:25 扫描（回测需至少 30 个交易日 `kline_daily_enriched`） |
| 本地目录 `kline_daily` | `backend/performance.py` | 历史未冻结收盘价及冻结缺股兜底 | 缺失时返回 `missing`（界面显示 `-`） |
| `ctx.api.extensionRequest` / `ctx.ui.openStockPreview` | `frontend/src/host/bridge.ts` | 前端调用扩展接口与打开宿主个股详情 | 缺 `extensionRequest` 时报错提示升级 TSP；缺 `openStockPreview` 时点击无动作 |
