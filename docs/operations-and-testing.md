# 开发、调度运维、打包发布与排障手册

> **文档目的**：面向开发、测试与日常运维人员，说明「竞价异动」扩展的交易日定时调度机制、故障容错策略、构建/打包/分享扩展包流程、自动化测试覆盖及 TSP 升级排障方法。

---

## 1. 交易日定时调度与运维行为

**当前实现**（`backend/scheduler.py` L26–33, L77–163、`backend/scanner.py` L28–30, L87–300、`backend/fuyao_auction.py` L25–29, L64–224）：

### 1.1 交易日调度时间表（北京时间 `Asia/Shanghai`）

调度器以 1 秒节拍运行后台守护线程，周末（`isoweekday() > 5`）直接跳过，工作日通过 `app.services.trading_day.is_trading_day(now)` 校验是否交易日（按日缓存）。

| 触发窗口 | 任务 | 前置开关条件 | 重试 / 容错策略 | 源码位置 |
|---|---|---|---|---|
| `09:19:30` – `09:30:00` | 预热全市场代码表 + 本地行业/概念/25日日 K | 需 `auto_enabled = true` | 每日触发一次（提前错开 9:20 节点）；fuyao 拉代码表失败时退回最近一份历史快照的代码表；本地特征预热失败仅告警不阻断 | `scheduler.py` L26, L84–90；`scanner.py` L87–105 |
| `09:20:10` – `09:21:00` | 采集 9:20 不可撤单阶段基线（`stage=live`） | 需 `auto_enabled = true` | 每日触发一次，过 `09:21:00` 不再补采（避免以晚间盘口冒充 9:20 基线）；采集失败仅写日志，**不阻断 9:25 正式出票**（9:20 演变字段置 `None`） | `scheduler.py` L27–28, L92–98；`scanner.py` L107–128 |
| `09:25:10` – `09:30:00` | 自动竞价终态扫描与出票（`stage=final`） | 需 `auto_enabled = true` 且当日无 `picks/<today>.json` | 每 `1.0s` 用沪深混合 100 只探针轮询，直到 `data_status ∈ {"ready", "final"}` 且数据时间戳日期为今日；最晚等到 `09:30:00`，**过窗放弃不补扫**；若时间戳非今日则记 `skipped` | `scheduler.py` L29–30, L100–108；`scanner.py` L144–215 |
| `15:05:00` – `20:00:00` | 全市场收盘价冻结（`closes/<today>.parquet`） | 当日未冻结、为交易日，且（`auto_enabled = true` 或历史上存在任意快照） | 冻结失败每 **`60s`** 重试一次直至 `20:00:00`；若程序在收盘期间未运行，后续查询该日时自动用 TSP 本地 `kline_daily` 兜底 | `scheduler.py` L31–33, L110–126；`performance.py` L260–291 |

### 1.2 并发拉取、坏代码隔离与多进程锁

- **单进程单实例租约**（`scheduler.py` L136–163）：启动时对 `<ext_root>/scheduler.lock` 执行 SQLite `BEGIN EXCLUSIVE` 独占锁；若 TSP 以多 worker 启动，只有一个进程能抢占租约并运行调度，其余进程记录日志并跳过调度。`GET /meta` 返回 `scheduler_running` 反映当前处理请求的进程状态。
- **扫描互斥锁**（`scanner.py` L67, L131–142）：自动/手动扫描共享非阻塞锁 `_run_lock`，并发触发手动扫描时接口返回 `409 Conflict`。
- **A 股正股代码过滤**（`fuyao_auction.py` L64–77）：仅保留 6 位数字正股：沪市 `60*`/`68*`、深市 `00*`/`30*`、北交所 `4*`/`8*`/`92*`，排除指数、ETF、可转债等。
- **批量拉取与容错**（`fuyao_auction.py` L26–29, L154–224）：
  - 每批 `100` 只、`16` 路并发、单批超时 `5.0s`；
  - 一般失败延迟 `0.3s` 立即重试 1 次；仍失败记入 `failed_batches`，**不中断其余批次**，扫描结束标为 `state="partial"` 并在出票记录写入 `partial: true`（前端顶部显示不完整告警横幅）；
  - 遇到 fuyao 未知代码错误码 `code="1002"` 时，自动递归**二分拆分批次**精准定位并剔除单个坏代码（记入内存 `_bad_codes` 与 `dropped_codes`），不连坐同批正常股票。
- **无系统弹窗打扰**：前后端均不调用桌面/操作系统通知接口。

---

## 2. 构建、打包与扩展分享

### 2.1 离线构建与发布包

**当前实现**（`scripts/build_package.py` L1–88、`frontend/package.json` L6–10）：

1. **版本递增约束**：每次发布新包必须提高 `extension.yaml` 中的 `version`（SemVer 格式），TSP 宿主拒绝安装同版本号但内容不同的扩展包。
   > **待确认差异**：`pyproject.toml` 中的 `version` 当前仍为 `1.0.0`，而 `extension.yaml` 已更新为 `1.2.0`（`pyproject.toml` 注释声明仅用于测试与代码检查配置，实际打包只读取 `extension.yaml`）。
2. **构建命令**：
   ```powershell
   # 首次安装前端依赖
   cd frontend
   pnpm install
   cd ..

   # 完整构建（执行 frontend pnpm build 并打包至 dist/custom.auction_surge-<version>.zip）
   python scripts/build_package.py

   # 使用 TSP 后端 Python 运行时顺带执行 TSP 官方 ExtensionPackageStore.inspect 预检
   uv run --project ..\tick-stock-panel\backend python scripts/build_package.py

   # 若前端 dist/extension.mjs 已构建，可跳过前端编译
   python scripts/build_package.py --skip-frontend
   ```
3. **包内清单**：包含 `extension.yaml`、`frontend/extension.mjs` 及 `backend/*.py` 全部 Python 模块。安装路径：TSP「设置 → 导入与备份」导入 ZIP 后**重启 TSP 后端**生效。

### 2.2 页面内「分享扩展包」机制

**当前实现**（`backend/share.py` L1–93、`backend/api.py` L198–211、`frontend/src/Page.tsx` L36–37、L907–918）：

- **前端入口默认隐藏**：`Page.tsx` 通过开关 `SHOW_SHARE_PACKAGE_BTN = false` 默认隐藏顶部「分享扩展包」按钮（不渲染到 DOM），避免日常使用中意外导出插件源码；后端 `GET /share/package` 接口与 `surgeApi.sharePackage` 完整保留，需重新开放入口时将该常量改为 `true` 并重新构建即可。
- 调用 `GET /share/package` 时，将当前运行中的 `backend/*.py`、前端产物 `frontend/extension.mjs`（开发环境兼容读取 `frontend/dist/extension.mjs`）以及**用户当前的全部策略列表**写入 `backend/seed_strategies.json` 一并打包。
- 自动生成高于当前版本且内容唯一的版本号：
  `<base_version>+share.<YYYYMMDDHHMMSS>.<sha256前8位>`
- 接收方在 TSP 安装并重启后端后，若其本地尚无 `strategies.json`，首次启动会以包内 `seed_strategies.json` 作为种子初始化，并自动补齐缺失的内置预设（`store.py` L109–120）。

---

## 3. 测试体系与质量检查

### 3.1 测试运行命令

**当前实现**（`tests/conftest.py`、`pyproject.toml`、`frontend/package.json`）：

后端测试依赖可导入的 TSP 后端 `app.*`（按环境变量 `TSP_BACKEND` → 同级目录 `../tick-stock-panel/backend` 顺序查找）：

```powershell
# 后端单元测试 + 集成测试（全部 mock fuyao，不发真实外网请求）
uv run --project ..\tick-stock-panel\backend --with pytest pytest -q

# 后端 Ruff 静态检查
uv run --project ..\tick-stock-panel\backend --with ruff ruff check backend tests scripts

# 前端测试、类型检查与生产构建
cd frontend
pnpm test
pnpm typecheck
pnpm build
```

### 3.2 现有自动化测试覆盖矩阵

**基于测试源码清点**（`tests/test_auction_surge.py` 39 项 + `frontend/src/*.test.*` 16 项）：

| 测试模块 | 覆盖的核心行为 | 位置 |
|---|---|---|
| 策略引擎与单位 | 8 套预设校验（含 V2 `preset_v2_median_dip` 与双龙头预设 `preset_dragon_dip`/`preset_dragon_surge`）、基础过滤（ST/双创/北交/停牌/市值）、`between` 闭区间与空值不匹配、文本运算符与非法输入报错、fuyao 实测单位核对、金额万元缩放、排序空值置底与 5600 行性能 | `tests/test_auction_surge.py` L187–345 |
| 抓取与扫描器 | 正股代码过滤、`1002` 坏代码二分隔离与重试、部分批次失败记录、等待 `ready`/`final` 状态、超时放弃、旧日期等待与跳过、扫描互斥锁、9:20 基线采集与演变计算 | `tests/test_auction_surge.py` L314–490, L857–875 |
| 收益与调度 | T+0 相对竞价价换算、`combine` 总盈亏、盘中实时→待定→冻结流转、10s 缓存与非今日记录丢弃、日 K 收盘兜底（含冻结缺股补齐）、日历与跨工作日 fail-closed、定时调度与节假日/晚启动跳过 | `tests/test_auction_surge.py` L491–668, L876–898 |
| 增强、信号与回测 | 13 项非互斥信号（7 机会 + 6 风控）与 9:20 演变、概念噪声清洗 + `±5%` 截尾均值 + V2 多维板块热度与归档、5 个情绪/龙头字段实盘回测对齐与深市 `ext_hy_ths`/换手兜底、`POST /strategies/backtest` 本地日 K 向量化回测 | `tests/test_auction_surge.py` L836–1275 |
| API、迁移与分享包 | 路由命名空间检查、策略 CRUD/settings、正式出票 vs 快照重算与 CSV 导出、历史正式出票信号重算刷新与下线标签过滤、扫描状态/409 冲突、v1 策略自动迁移（保留自定义）、分享包生成与安装初始化 | `tests/test_auction_surge.py` L669–803, L829–856, L1286–1330 |
| 前端 Page Pack 与页面 | Page Pack v1 契约、`ctx.api.extensionRequest` 桥接与旧宿主报错、样式注入与卸载清理、百分比/空值格式化、表格渲染与个股详情触发、隐藏「分享扩展包」按钮断言、策略切换与重算标签、日历选择器、部分失败告警、空状态、搜索与快排、情绪条/多信号筛选/列定制/回测弹窗、万元换算 | `frontend/src/extension.test.tsx`、`Page.test.tsx`、`StrategyEditor.test.ts` |

---

## 4. 常见排障与 TSP 升级复核清单

### 4.1 常见问题排查

| 现象 | 排查要点与原因 | 源码依据 |
|---|---|---|
| 页面顶部提示「fuyao 数据源未就绪」且无法扫描 | fuyao 插件未加载或未在 TSP「设置 → 数据源」配置 API Key；本扩展为 **fail-closed**，不自动降级到其他行情源 | `fuyao_auction.py` L36–46；`Page.tsx` L822–827 |
| 页面提示 `503 竞价异动扩展尚未就绪` | TSP 后端扩展 `startup()` 尚未完成或启动异常 | `api.py` L61–65；`backend/__init__.py` L42–57 |
| 09:25:10 未自动扫描 | ① 检查右上角「9:25:10 自动扫描」开关是否开启（默认关闭）；② 检查当天是否为交易日或当日已有 `picks/<date>.json`；③ 若多 worker 部署，检查 `/meta` 中 `scheduler_running` 及 `scheduler.lock`；④ 超过 `09:30:00` 启动不补扫，需手动点「立即扫描」 | `scheduler.py` L82–108, L136–147 |
| 领涨概念 / 行业 / 昨涨 / 竞价量比列显示 `-` | 对应 TSP 本地数据集（`ext_gn_ths` / `ext_hy_ths` / `kline_daily_enriched`）未下载或不含目标日之前的数据；缺失时平滑降级为 `None` | `enrich.py` L301–501, L560–579 |
| 9:20→9:25 演变列显示 `-` | 未开启自动扫描或启动晚于 `09:21:00`，未在有效窗口内采集到当日 09:20:10 基线；手动 9:25 后扫描不会回溯 9:20 基线 | `scheduler.py` L27–28, L92–98；`scanner.py` L243–247 |
| 点击「历史回测」报错“历史日K不足 30 个交易日” | TSP 本地 `kline_daily_enriched` 日期目录少于 30 天，需先在 TSP 同步历史增强日 K | `enrich.py` L736–739 |
| 当天出票告警“有 N 批数据拉取失败，名单可能不全” | 9:25 拉取 fuyao 期间有批次超时或报错，可稍后点击「立即扫描」并确认覆盖（`force=true`）重新拉全市场快照 | `scanner.py` L253–279；`Page.tsx` L525–530, L1132–1137 |
| 点击表格行无反应 | 当前 TSP 宿主版本未提供 `ctx.ui.openStockPreview`，需升级 TSP 宿主 | `frontend/src/host/bridge.ts` L51–55 |

### 4.2 TSP 宿主升级后复核项

当 TSP 宿主版本升级后，建议先运行全套前后端测试，并重点复核以下耦合点：
1. `app.extensions` 注册接口与 `CoreMarketAccess.get_realtime_stocks()` 返回字段（`symbol`、`last_price`、`prev_close`、`timestamp`）；
2. `app.plugins.fuyao.client.FuyaoClient._get` / `snapshot_all()`、`availability()`、`get_api_key()`（注：fuyao 插件未公开竞价快照方法，本扩展直接继承 `FuyaoClient` 调用私有 `_get`）；
3. `app.data_providers.custom`、`app.services.trading_day.is_trading_day`、`app.market_time.cn_now` / `CN_TZ`；
4. TSP 本地目录与字段列名：`kline_daily_enriched`、`kline_daily`、`ext_data/ext_hy_ths/part.parquet`、`ext_data/ext_gn_ths/part.parquet`、`instruments/instruments.parquet`；
5. `frontend/src/host/format.ts` / `Modal.tsx` / `PageHeader.tsx` 与宿主 UI 展示口径是否保持一致。
