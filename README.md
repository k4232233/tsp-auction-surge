# 竞价异动 · TSP 扩展包

Tick Stock Panel (TSP) 的独立扩展（Kurumi Noir Pro 风格）：每个交易日 **09:20:10** 采集不可撤单竞价基线，**09:25:10** 获取 fuyao 集合竞价终态快照，结合 TSP 本地日 K、同花顺行业与细分题材概念完成双轨共振增强与 13 项盘前信号打标，按策略出票并持续追踪 T+0 / T+1 / 总盈亏，内置 120/232 个交易日历史回测。

打包成 `tick-extension-package` v1，在 TSP「设置 → 导入与备份」安装，**重启 TSP 后端**后侧栏出现「竞价异动」。

- 用户上手手册（8 套策略实操解读、行情选型速查、大盘情绪条与全量 63 字段通俗说明）：[docs/user-strategy-guide.md](docs/user-strategy-guide.md)
- 系统架构与工程文档：[docs/design.md](docs/design.md) · [docs/algorithms-and-signals.md](docs/algorithms-and-signals.md) · [docs/api-and-data.md](docs/api-and-data.md) · [docs/sector-strength-v2-plan.md](docs/sector-strength-v2-plan.md) · [docs/operations-and-testing.md](docs/operations-and-testing.md)

## 核心功能

### 1. 盘前扫描时序（零系统弹窗打扰）
- **09:19:30**：错峰预热全市场股票池、本地历史日 K、同花顺行业与细分题材概念缓存。
- **09:20:10**：在 `09:20:10`–`09:21:00` 窗口内采集不可撤单阶段 `stage=live` 基线（过窗不补采），用于计算 **9:20→9:25 竞价演变（`auction_delta_pct`）** 与 **尾盘放量倍数（`auction_amt_mult`）**。
- **09:25:10**：沪深混合探针确认终态后拉取全市场快照并增强出票；**15:05** 自动冻结全市场收盘价（缺失个股自动用本地日 K 兜底）。

### 2. 行业 + 概念双轨共振与 V2 多维板块强度
- **零额外网络请求**：直接读取 TSP 本地 `kline_daily_enriched`、`ext_data/ext_hy_ths`、`ext_data/ext_gn_ths` 与 `instruments`，任一本地数据缺失时平滑降级、不阻断扫描；同花顺行业/概念表按内容哈希自动归档至 `taxonomy/`，历史快照重算无归属漂移。
- **全市场截面口径**：市场情绪与板块截面统计纳入沪深主板 + 创业板（`30*`）+ 科创板（`688*`/`689*`），剔除 ST、北交所及停牌零成交股；概念清洗剔除宽基/风格噪声（`ST` 采用词边界正则防误删），仅保留成分股 **8~150 只** 且当日 ≥5 只有效股的真实细分题材。
- **V1 截尾均值 + V2 多维强度并行 + 9:25 情绪/龙头因子**：保留 V1 `[-5%, +5%]` 截尾强弱/折溢价字段稳定支撑既有预设；同时提供 V2 贝叶斯收缩中位数（`k=8`）、红盘/强势/涨停共振以及 5 个情绪与龙头因子（`mkt_red_ratio`、`prev_lu_open_prem`、`ret_10d`、`ma5_ma20_spread`、`touch_lu_10d`，总字段 63 个），以统一收缩综合热度 `heat`（要求近涨停 ≥2 只才触发共振加分）评选领涨概念与行业 Top 3，芯片展示真实原始均值。
- **透明综合评分（`alpha_score`，10~98 分）**：融合行业+概念双轨强度（双共振额外加分，无细分概念股自动回退行业权重）、相对板块折溢价、昨换手/振幅筹码稳定度、竞价额流动性保护（`<50万` / `<100万` 轻度扣分）、盘口未匹配承接与 9:20→9:25 演变。

### 3. 13 项非互斥盘前信号
单只股票命中多项规则时全部展示（表格行内风控警示优先置顶，最多直接显示 3 个并支持 `+N` 悬停查看），支持在 9:25 市场情绪条一键点击筛选：
- **机会信号（7 项）**：`首板弱转强`、`连板加速`、`断板反包`、`竞价弱转强`、`大单抢筹`、`放量点火`、`强势补涨`
- **风控警示（6 项）**：`竞价强转弱`、`大单压盘`、`核按钮风险`、`高位破位`、`追高警示`、`爆量分歧`

### 4. 8 套实证预设策略与内置历史回测
- 预设策略（5 低吸 + 3 右侧）：`行业+概念双共振低吸`（默认）、`中位主线广度精选`（V2 低频精选）、`主线真龙多头低吸`（多头龙头回踩低吸，232 日四季全正、次日冲高 >1% 达 71.9%）、`涨停基因分歧承接`、`强阳洗盘承接`、`超强龙头·顺风加速`（主板+创业板，9:25 双情绪门控，震荡退潮自动空仓）、`首板弱转强 / 断板反包`、`主线概念强势抢筹`。
- 内置 Polars 向量化回测（`POST /strategies/backtest`，支持 50 个非盘口字段、次日停牌跨期保护及深市 `ext_hy_ths` 名称/流通市值兜底）：一键查看任意自定义策略在近 **120 / 232 个交易日** 的样本内（IS）与样本外（OOS）T+0、T+1、总盈亏及次日冲高 >1% 概率。
- 界面默认精简展示 **9 列核心决策指标**（支持 38 个可开关列本地持久化）、**领涨概念 / 领涨行业 Top 3** 点击快筛、近 **1 年** CSV 导出及日历快照日期切换。

## 目录

| 路径 | 内容 |
| --- | --- |
| `extension.yaml` | 扩展包清单。**每次发布都要提高 `version`**，TSP 拒绝同版本不同内容 |
| `backend/` | 后端模块（`api.py`、`enrich.py`、`fields.py`、`scanner.py`、`scheduler.py`、`strategy.py`、`performance.py`、`store.py` 等），运行时依赖 TSP 的 `app.*` |
| `frontend/` | Page Pack 页面（React + React Query + Tailwind），构建为单文件 `dist/extension.mjs` |
| `tests/` | 后端单元测试与接口/回测端到端测试 |
| `scripts/build_package.py` | 构建前端并打 ZIP，用 TSP 运行时自动做扩展包预检 |

## 打包

```powershell
cd frontend
pnpm install          # 首次
cd ..
python scripts/build_package.py
```

产物 `dist/custom.auction_surge-<version>.zip`。用 TSP 后端的 Python 运行时会自动跑一遍 TSP 自己的包预检（前端已构建时可加 `--skip-frontend`）：

```powershell
uv run --project ..\tick-stock-panel\backend python scripts/build_package.py
```

## 测试

后端测试需要 TSP 后端可导入。默认找同级目录 `../tick-stock-panel/backend`，也可用环境变量 `TSP_BACKEND` 指定。

```powershell
uv run --project ..\tick-stock-panel\backend --with pytest pytest -q
uv run --project ..\tick-stock-panel\backend --with ruff ruff check backend tests scripts

cd frontend
pnpm test
pnpm typecheck
pnpm build
```

## 与 TSP 的约定

- 扩展 ID `custom.auction_surge`，前端清单、后端 `EXTENSION_ID`、`extension.yaml` 三处一致。
- 接口全部位于 `/api/extensions/custom.auction_surge/`，页面经 `ctx.api.extensionRequest` 调用。
- 打开个股详情用 `ctx.ui.openStockPreview`；旧宿主没有该能力时点击无反应。
- 页面样式由本项目编译，限定在 `.tsp-as` 容器内，不注入 Tailwind preflight；不推送 Windows 系统通知。
- `frontend/src/host/` 是宿主组件和格式化函数的最小副本（TSP 为 MIT 许可）。TSP 修改相应展示口径时同步。
- 用户数据在 TSP 的 `data/user_data/extensions/auction_surge/`；卸载扩展不会删除它。

## 升级 TSP 时复核

后端用到下列 TSP 内部接口与本地数据目录，TSP 升级后先跑一遍测试：

| 用到的 | 位置 |
| --- | --- |
| `app.extensions` 注册契约、`CoreMarketAccess` | `__init__.py`、`performance.py` |
| fuyao 插件 `FuyaoClient._get`、`availability`、`get_api_key` | `fuyao_auction.py`（插件没有竞价快照的公开方法） |
| `app.data_providers.custom`、`app.services.trading_day` | 交易日历、可用性判断 |
| `app.market_time` | 北京时间 |
| `kline_daily_enriched`、`ext_data/ext_hy_ths`、`ext_data/ext_gn_ths`、`instruments/instruments.parquet` | `enrich.py`（缺失时优雅降级） |

兼容的 TSP 版本写在 `extension.yaml` 的 `requires_app`。
