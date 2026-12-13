# HTTP API 契约、数据模型与存储配置说明

> **文档目的**：记录「竞价异动（`custom.auction_surge`）」扩展对外提供的全部 16 个 HTTP 接口契约、本地文件存储结构、Parquet/JSON Schema、策略版本自动迁移机制、TSP 宿主集成契约及前后端配置项。不记录任何真实 API Key 或敏感凭据。

---

## 1. 扩展集成契约

### 1.1 后端注册契约

**当前实现**（`extension.yaml` L1–15、`backend/extension.py` L1–5、`backend/__init__.py` L25–57）：

- **扩展 ID**：`EXTENSION_ID = "custom.auction_surge"`（与 `extension.yaml` 的 `id` 及前端 `frontend/src/client.ts` 的 `EXTENSION_ID` 三处严格一致）。
- **入口模块**：`extension.yaml` 声明 `backend: backend.extension`，转发 `backend/__init__.py` 中的：
  - `EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION`（当前 `1`）；
  - `setup(registrar: BackendExtensionRegistrar)`：挂载前缀为 `/api/extensions/custom.auction_surge` 的 FastAPI `APIRouter`；
  - `startup(context: ExtensionContext)`：创建 `AuctionSurgeService(context.data_dir, lambda: market)`，尝试抢占 SQLite 单实例租约并启动调度线程，注册 `atexit.register(service.scheduler.stop)`。重复调用时会先停止旧调度器。

### 1.2 前端 Page Pack SDK v1 契约

**当前实现**（`frontend/src/extension.tsx` L1–60、`frontend/src/host/bridge.ts` L1–55）：

- `extension.yaml` 声明 `frontend: frontend/extension.mjs`（构建产物位于 `frontend/dist/extension.mjs`）。
- 导出 `default extension`：`id = 'custom.auction_surge'`、`apiVersion = 1`、路由 `path: '/auction-surge'`、侧栏导航 `{ id: 'auction-surge', routeId: 'auction-surge', label: '竞价异动', icon: 'Zap' }`。
- 宿主能力调用仅通过 `mount(el, ctx)` 注入的 `ctx`（或兜底 `window.__TSP_EXT__`）：
  - `ctx.api.extensionRequest(extensionId, path, init)`：所有扩展 API 请求均经此方法发送（同源、自动携带宿主登录态、`quiet: true` 由页面自管错误展示）；默认超时 `30s`，回测 `60s`，下载 CSV `60s`，打包分享 `120s`（`client.ts` L211–271）。
  - `ctx.ui.openStockPreview({ symbol, name, navList })`：点击明细行打开个股详情，旧宿主无此方法时静默返回 `false`。

---

## 2. HTTP API 契约清单

**统一前缀**：`/api/extensions/custom.auction_surge`（`backend/__init__.py` L27、`backend/api.py` L57–213）。

**全局前置条件与认证**：
- 认证与登录态由 TSP 宿主 FastAPI 中间件统一管理（本扩展路由自身不额外实现鉴权）。
- 当 `startup()` 尚未完成（`get_service() is None`）时，除模块未加载外所有接口统一返回 **`503`**（`"竞价异动扩展尚未就绪, 请稍后刷新"`，`api.py` L61–65）。
- 所有带 `date` / `start` / `end` 参数的接口使用正则 `^\d{4}-\d{2}-\d{2}$` 与 `date.fromisoformat` 校验，格式错误或无效日期返回 **`400`**（`api.py` L20, L46–54）。
- Pydantic 请求体均配置 `ConfigDict(extra="forbid")`，传入未定义字段由 FastAPI 返回 `422`。

### 2.1 接口总表（共 16 个端点）

| # | 方法与路径 | 请求参数 / 请求体 | 关键响应结构 | 错误码 | 副作用 | 源码行号 |
|---:|---|---|---|---|---|---|
| 1 | `GET /meta` | 无 | `{fields, ops: {numeric, string, labels}, settings, fuyao: {available, message}, scheduler_running}` | 503 | 无（探测 fuyao 可用性） | `api.py` L67–78 |
| 2 | `GET /settings` | 无 | `{auto_enabled: bool, strategy_id: str}` | 503 | 无 | `api.py` L80–82 |
| 3 | `PUT /settings` | Body `SettingsPatch`: `{auto_enabled?: bool, strategy_id?: str}` | 更新后的 `Settings` | 400（策略不存在）, 422, 503 | 原子写 `settings.json` | `api.py` L84–89 |
| 4 | `GET /strategies` | 无 | `{items: Strategy[], current: str}` | 503 | 首次访问初始化或触发策略版本迁移写 `strategies.json` | `api.py` L92–96 |
| 5 | `POST /strategies` | Body: `Strategy` JSON（无 `id` 时自动生成 `user_<8位hex>`） | 创建后的规范化 `Strategy` | 400（校验失败或 ID 冲突）, 503 | 原子写 `strategies.json` | `api.py` L98–105 |
| 6 | `PUT /strategies/{strategy_id}` | Path `strategy_id`；Body: `Strategy` JSON | 更新后的规范化 `Strategy` | 400（校验失败）, 404（不存在）, 503 | 原子写 `strategies.json` | `api.py` L107–115 |
| 7 | `DELETE /strategies/{strategy_id}` | Path `strategy_id` | `{ok: true}` | 400（至少保留一个策略）, 404, 503 | 原子写 `strategies.json`；若删除当前策略则同步切至剩余第一套并写 `settings.json` | `api.py` L117–125 |
| 8 | `POST /strategies/{strategy_id}/reset` | Path `strategy_id` | 恢复默认后的预设 `Strategy` | 404（非内置预设）, 503 | 原子写 `strategies.json` | `api.py` L127–132 |
| 9 | `POST /strategies/preview` | Body `PreviewRequest`: `{strategy: dict, date?: "YYYY-MM-DD"}` | `{date, count, items}`（`items` 最多返回前 **50** 条） | 400（策略/日期无效）, 422, 503 | 无（仅读缓存/快照） | `api.py` L134–139 |
| 10 | `POST /strategies/backtest` | Body `BacktestRequest`: `{strategy: dict, days?: int=232}`（自动限幅 `30~500`） | `{date_range, total_days, skipped_fields, d120, d232, is, oos}` | 400（策略无效或本地日 K 不足 30 日）, 422, 503 | 无（首次加载建内存回测宽表缓存） | `api.py` L141–147 |
| 11 | `GET /dates` | 无 | `{items: [{date, has_snapshot, has_picks}, ...]}`（按日期降序） | 503 | 无 | `api.py` L150–152 |
| 12 | `GET /picks` | Query: `date?`, `strategy_id?`, `recompute?=false` | 见 2.2 详细结构 | 400（日期无效）, 404（策略不存在）, 503 | 当日 15:05 后首次查且未冻结时触发收盘冻结写 `closes/<date>.parquet` | `api.py` L154–163 |
| 13 | `GET /scan/status` | 无 | `{state, busy, trigger?, date?, message?, started_at?, finished_at?, picked_at?, timings?, counts?, errors?}` | 503 | 无 | `api.py` L166–169 |
| 14 | `POST /scan` | Body `ScanRequest`: `{force?: bool=false}` | `{accepted: true}`（后台线程异步执行） | 409（扫描进行中）, 422, 503 | 后台拉取 fuyao 并写 `picks` / `snapshots` | `api.py` L171–176 |
| 15 | `GET /export.csv` | Query: `start?`, `end?`, `strategy_id?`, `recompute?=false` | `text/csv; charset=utf-8`（含 UTF-8 BOM `\ufeff`），最多导出近 1 年（`365` 自然日内）数据 | 400, 404, 503 | 同 `/picks`（按日评估收益） | `api.py` L179–196 |
| 16 | `GET /share/package` | 无 | `application/zip`，文件名 `auction-surge-<version>.zip`（后端保留；前端按钮默认通过 `SHOW_SHARE_PACKAGE_BTN = false` 隐藏） | 501（缺 manifest 或前端产物）, 503 | 无（内存中生成 ZIP） | `api.py` L198–211 |

### 2.2 `GET /picks` 核心响应字段

**当前实现**（`backend/service.py` L150–167、`frontend/src/client.ts` L116–150）：

```json
{
  "date": "2026-12-09",
  "dates": [{ "date": "2026-12-09", "has_snapshot": true, "has_picks": true }],
  "official": true,
  "source": "official | recomputed | no_snapshot | none",
  "record_strategy": { "id": "preset_sector_dip", "name": "行业+概念双共振低吸" },
  "picked_at": "2026-12-09T09:25:13+08:00",
  "partial": false,
  "strategy": { "id": "preset_sector_dip", "name": "行业+概念双共振低吸" },
  "items": [ { "rank": 1, "thscode": "000001.SZ", "t0": 0.021, "t1": null, "total": 0.021, "signals": [] } ],
  "perf": { "t0_status": "frozen", "t1_status": "pending", "t1_date": null },
  "stats": {
    "t0": { "n": 5, "win_rate": 0.8, "avg": 0.015 },
    "t1": { "n": 0, "win_rate": null, "avg": null },
    "total": { "n": 5, "win_rate": 0.8, "avg": 0.015 }
  },
  "market_summary": {
    "med_pct": 0.12, "avg_pct": 0.18, "red_ratio": 58.3, "strong_ratio": 12.4, "prev_lu_open_prem": 1.45, "total_stocks": 4800,
    "top_industries": [], "top_concepts": [], "signals": {},
    "has_kline": true, "has_industry": true, "has_concept": true, "has_920": true
  },
  "snapshot_meta": { "collected_at": "...", "counts": {}, "timings": {}, "has_920_baseline": true }
}
```

### 2.3 `GET /export.csv` 导出格式

**当前实现**（`backend/service.py` L23, L186–217）：
- 最多导出近 1 年（以当前业务日期往前 **`MAX_EXPORT_DAYS = 365`** 个自然日内；即便显式传入更早的 `start` 也会自动截断至近 1 年，对齐 fuyao 交易日历覆盖窗口）。
- 输出带 UTF-8 BOM（`\ufeff`），便于 Excel 直接打开无乱码。
- 表头顺序：`日期, 策略, 来源(正式出票/按策略重算), 名次` + `ALL_FIELDS` 全部 63 列（带单位括号） + `T+0(%), T+1(%), 总盈亏(%)`（百分数保留 2 位小数，空值输出 `-`）。

---

## 3. 本地存储模型与文件 Schema

**当前实现**（`backend/store.py` L1–349）：

扩展数据统一存放于 TSP 数据目录 `<TSP_DATA_DIR>/user_data/extensions/auction_surge/`，卸载扩展不会自动删除该目录。所有 JSON 与 Parquet 写入均采用**同目录临时文件 + `os.replace` 原子替换**（`store.py` L55–70, L252–260, L322–330）。

| 文件路径 | 格式 | Schema / 关键字段 | 写入时机与不可变策略 |
|---|---|---|---|
| `settings.json` | JSON | `{"auto_enabled": false, "strategy_id": "preset_sector_dip"}` | 修改开关、切换/删除当前策略或策略迁移时更新 |
| `strategies.json` | JSON | `{"version": 5, "items": [Strategy...]}` | 首次初始化由 `seed_strategies.json`（分享包）优先、再补齐内置 8 套预设；CRUD/重置时更新 |
| `snapshots/<YYYY-MM-DD>.parquet` | Parquet | `SNAPSHOT_STORAGE_FIELDS` 共 **20 列**（3 `Utf8` + 17 `Float64`，含原始 15 字段 + `unmatched_amount` + 9:20 基线 4 字段） | 9:25 扫描出票后写入；默认**不可变**，已有快照时仅 `force=true` 覆盖 |
| `snapshots/<YYYY-MM-DD>.meta.json` | JSON | `date`, `timestamp_ms`, `auction_phase`, `data_status`, `collected_at`, `trigger`, `timings`, `counts`, `errors`(最多 5 条), `has_920_baseline` | 与快照同步写入 |
| `picks/<YYYY-MM-DD>.json` | JSON | `date`, `picked_at`, `trigger`, `strategy`(完整副本), `items`(含 `rank` 与增强字段), `universe`, `rows`, `partial` | 9:25 扫描完成时**先于快照 Parquet 写入**；已有出票时仅 `force=true` 覆盖 |
| `closes/<YYYY-MM-DD>.parquet` | Parquet | `symbol`(Utf8), `last_price`(Float64), `prev_close`(Float64), `pct`(Float64) | 15:05 定时冻结或 15:05 后首次查询当日 `/picks` 时写入 |
| `closes/<YYYY-MM-DD>.meta.json` | JSON | `date`, `frozen_at`, `count` | 与收盘冻结同步写入 |
| `taxonomy/{hy,gn}_<YYYY-MM-DD>.parquet` + `index.json` | Parquet / JSON | 同花顺行业/概念表原样副本及最新 SHA256 索引 | 预热/扫描时仅当 `target_date >= 最新归档日` 且源表哈希变更时原子写入；历史重算按 `<= target_date` 匹配最近归档防漂移 |
| `scheduler.lock` | SQLite | 空锁文件（`BEGIN EXCLUSIVE` 事务锁） | 调度器启动时持有，保证多 worker 仅单进程运行调度（`scheduler.py` L142–148） |

### 3.1 策略版本迁移规则（`version < 5`）

**当前实现**（`backend/store.py` L44, L199–215）：
- 当前 `_STRATEGIES_VERSION = 5`。
- 当读取 `strategies.json` 发现 `version < 5` 时：
  1. 剔除所有 `LEGACY_PRESET_IDS | PRESET_IDS` 中的旧版预设，**完整保留全部用户自定义策略**；
  2. 追加最新版 8 套实证预设（含新增 `preset_dragon_dip`「主线真龙多头低吸」与 `preset_dragon_surge`「超强龙头·顺风加速」）并写回 `version: 5`；
  3. 若 `settings.json` 中的 `strategy_id` 指向已退役旧预设（`preset_standard` / `preset_relay` / `preset_dip`），自动切换至 `DEFAULT_STRATEGY_ID`（`preset_sector_dip`）。

### 3.2 内存缓存清单

| 缓存对象 | 位置 | 容量 / 失效策略 | 用途 |
|---|---|---|---|
| `AuctionSurgeStore._snapshot_cache` | `store.py` L41, L84, L268–291 | `OrderedDict` LRU，最多 **4** 天 | 加速当日出票后立即重算与历史快照读取 |
| `AuctionSurgeService._enriched_cache` | `service.py` L44–64 | 字典 FIFO，最多 **6** 项（键含 `date:len:id(rows)`） | 缓存增强后快照与 `market_summary`，避免切策略重复计算截面 |
| `LocalEnricher._hy_cache` / `_gn_cache` | `enrich.py` | 按 `(解析后的路径, st_mtime)` 缓存，最多 8 项 | 缓存同花顺行业与清洗后细分概念映射（支持历史归档） |
| `LocalEnricher._kline_cache` | `enrich.py` L297, L496–500 | FIFO，最多 **8** 个目标交易日 | 缓存目标日之前的 25 日历史日 K 聚合特征 |
| `LocalEnricher._bt_cache` | `enrich.py` L298, L740–743 | 按 `最新日K日期:总天数` 失效 | 缓存 Polars 回测宽表，避免重复扫描全年 Parquet |
| `Performance._live` | `performance.py` L38, L117–155 | `LIVE_CACHE_TTL_S = 10.0s` + 跨日失效（`freeze()` 主动清空） | 防止多用户/轮询频繁拉取全市场实时行情 |
| `Performance._calendar_cache` / `Scheduler._trading_cache` | `performance.py` L115, L229–238；`scheduler.py` L51, L65–72 | 按当日 `date` 缓存 | 避免频繁查询 fuyao 交易日历与交易日探针 |

---

## 4. 外部读取的 TSP 本地数据表与配置项

### 4.1 读取的 TSP 本地 Parquet（只读，不修改）

> 日 K 价格字段（`open` / `high` / `low` / `close`）的复权口径**直接以 TSP 宿主本地存储数据是否复权为准**，本扩展只读消费，不额外做二次复权处理。

| TSP 相对路径 | 消费模块 | 读取列 | 缺失时行为 |
|---|---|---|---|
| `kline_daily_enriched/date=YYYY-MM-DD/*.parquet` | `enrich.py` | `symbol`, `date`, `open`, `high`, `low`, `close`, `volume`, `amount`, `turnover_rate`, `consecutive_limit_ups` | 实盘增强字段置 `None`；回测不足 30 日抛 `ValueError` |
| `ext_data/ext_hy_ths/part.parquet` | `enrich.py` | `symbol`/`股票代码` 及含 `"行业"` 的首列 | 行业字段置空/`None`，不阻断扫描 |
| `ext_data/ext_gn_ths/part.parquet` | `enrich.py` | `symbol`/`股票代码` 及含 `"概念"` 的首列 | 概念字段置空/`None`，评分自动回退至纯行业权重 |
| `instruments/instruments.parquet` | `enrich.py`（仅回测） | `symbol`, `name`, `float_shares` | 若缺失文件或不含深市标的，自动用 `ext_hy_ths` `股票简称` 兜底名称、用 `prev_amount / (prev_turnover / 100)` 兜底流通市值 |
| `kline_daily/date=YYYY-MM-DD/*.parquet` | `performance.py` | `symbol`, `close` | 历史未冻结日无法兜底，状态返回 `missing` |

### 4.2 配置项与环境变量汇总

| 配置项 / 键名 | 所属层 | 类型/单位 | 默认值 | 来源与优先级 | 是否敏感 | 证据位置 |
|---|---|---|---|---|---|---|
| `auto_enabled` | 后端用户配置 | `bool` | `false` | `settings.json`（可通过 `PUT /settings` 修改） | 否 | `store.py` L87–93 |
| `strategy_id` | 后端用户配置 | `str` | `"preset_sector_dip"` | `settings.json`（迁移或删除当前策略时自动修正） | 否 | `store.py` L92, L144–146 |
| `TSP_BACKEND` | 测试/打包环境变量 | 路径 `str` | `../tick-stock-panel/backend` | 环境变量优先于同级目录默认路径 | 否 | `tests/conftest.py` L12；`scripts/build_package.py` L47–48 |
| fuyao API Key | TSP 宿主插件配置 | `str` | 无（需在 TSP 设置中配置） | 经 `app.plugins.fuyao.provider.get_api_key()` 读取，**本扩展不存储、不输出该密钥** | **是** | `fuyao_auction.py` L51, L57–59 |
| `tsp-as-visible-cols-v4` | 前端浏览器配置 | JSON `string[]` | 9 个默认列键 | `window.localStorage`（读取失败或空数组时回退 `DEFAULT_VISIBLE_COLS`） | 否 | `Page.tsx` L157–174, L407–421 |
