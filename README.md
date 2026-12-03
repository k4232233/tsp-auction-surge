# 竞价异动 · TSP 扩展包

Tick Stock Panel (TSP) 的独立扩展：每个交易日 9:25 取 fuyao 集合竞价终态快照，按当前策略出票，统计 T+0 / T+1 / 总盈亏。

打包成 `tick-extension-package` v1，在 TSP「设置 → 导入与备份」安装，**重启 TSP 后端**后侧栏出现「竞价异动」。

设计与口径见 [docs/design.md](docs/design.md)，原始需求计划见 [docs/plan.md](docs/plan.md)。

## 目录

| 路径 | 内容 |
| --- | --- |
| `extension.yaml` | 扩展包清单。**每次发布都要提高 `version`**，TSP 拒绝同版本不同内容 |
| `backend/` | 后端模块 (FastAPI 路由、扫描、调度、存储)，运行时依赖 TSP 的 `app.*` |
| `frontend/` | Page Pack 页面 (React + React Query + Tailwind)，构建为单文件 `dist/extension.mjs` |
| `tests/` | 后端测试 |
| `scripts/build_package.py` | 构建前端并打 ZIP |

## 打包

```powershell
cd frontend
pnpm install          # 首次
cd ..
python scripts/build_package.py
```

产物 `dist/custom.auction_surge-<version>.zip`。用 TSP 后端的 Python 运行时会自动跑一遍 TSP 自己的包预检：

```powershell
..\tick-stock-panel\backend\.venv\Scripts\python.exe scripts\build_package.py
```

## 测试

后端测试需要 TSP 后端可导入。默认找同级目录 `../tick-stock-panel/backend`，也可用环境变量 `TSP_BACKEND` 指定。

```powershell
uv run --project ..\tick-stock-panel\backend --with pytest pytest -q
uv run --project ..\tick-stock-panel\backend --with ruff ruff check backend tests scripts

cd frontend
pnpm test
pnpm typecheck
```

## 与 TSP 的约定

- 扩展 ID `custom.auction_surge`，前端清单、后端 `EXTENSION_ID`、`extension.yaml` 三处一致。
- 接口全部位于 `/api/extensions/custom.auction_surge/`，页面经 `ctx.api.extensionRequest` 调用。
- 打开个股详情用 `ctx.ui.openStockPreview`；旧宿主没有该能力时点击无反应。
- 页面样式由本项目编译，限定在 `.tsp-as` 容器内，不注入 Tailwind preflight；颜色读宿主 CSS 变量，跟随主题。
- `frontend/src/host/` 是宿主组件和格式化函数的最小副本（TSP 为 MIT 许可）。TSP 修改相应展示口径时同步。
- 用户数据在 TSP 的 `data/user_data/extensions/auction_surge/`；卸载扩展不会删除它。

## 升级 TSP 时复核

后端用到下列 TSP 内部接口，TSP 升级后先跑一遍测试：

| 用到的 | 位置 |
| --- | --- |
| `app.extensions` 注册契约、`CoreMarketAccess` | `__init__.py`、`performance.py` |
| fuyao 插件 `FuyaoClient._get`、`availability`、`get_api_key` | `fuyao_auction.py`（插件没有竞价快照的公开方法） |
| `app.data_providers.custom`、`app.services.trading_day` | 交易日历、可用性判断 |
| `app.market_time` | 北京时间 |

兼容的 TSP 版本写在 `extension.yaml` 的 `requires_app`。
