"""【竞价异动】扩展: 9:25 集合竞价快照 + 自定义筛选策略 + T+0 / T+1 涨跌统计。

- 数据源: fuyao ``GET /api/a-share/auction/snapshot`` (stage=final), 只取 9:25 终态;
- 每天存一份全标的快照, 只按「当前选中」策略出票, 正式出票记录不随策略修改而变;
- T+0 / T+1 用实时行情 (``MarketAccess.get_realtime_stocks``), 15:05 冻结收盘值;
- 调度由本扩展自管 (页面开关), 不走「数据」页扩展数据采集器;
- 可从页面导出为 tick-extension-package 分享 (含当前策略), 统计数据导出 CSV。

独立项目, 以 tick-extension-package 安装进 TSP; 接口位于
``/api/extensions/custom.auction_surge/``。运行时依赖 TSP 提供的 ``app.*`` 模块。
"""
from __future__ import annotations

import atexit
import logging

from app.extensions import (
    BACKEND_EXTENSION_API_VERSION,
    BackendExtensionRegistrar,
    ExtensionContext,
)

logger = logging.getLogger(__name__)

EXTENSION_ID = "custom.auction_surge"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION
API_PREFIX = f"/api/extensions/{EXTENSION_ID}"

_service = None


def get_service():
    return _service


def setup(registrar: BackendExtensionRegistrar) -> None:
    from .api import build_router

    registrar.include_router(build_router(API_PREFIX, EXTENSION_ID, get_service))


def startup(context: ExtensionContext) -> None:
    """创建服务并启动调度线程 (快速返回, 不发网络请求)。"""
    global _service
    from app.extensions.market_access import CoreMarketAccess

    from .service import AuctionSurgeService

    if _service is not None:  # 重复启动 (测试 / 重载) 先释放旧调度与租约
        _service.scheduler.stop()
    market = context.market or CoreMarketAccess(context.data_dir, context.repository)
    service = AuctionSurgeService(context.data_dir, lambda: market)
    if service.scheduler.start():
        atexit.register(service.scheduler.stop)
    else:
        logger.info("auction_surge: 调度未在本进程启动 (单实例租约)")
    _service = service
