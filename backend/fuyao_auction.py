"""fuyao A 股集合竞价快照 (``GET /api/a-share/auction/snapshot``) 批量拉取。

接口: ``thscodes`` 逗号分隔, 单次 ≤100; ``stage=final`` 取 9:25 终态。
本模块复用 fuyao 插件的 HTTP 客户端 (认证 / 信封解包 / 错误码), 只新增竞价端点,
不改动插件本身。

出票速度要点:
- universe (全部代码) 由 09:20 预热一次性取好并切批;
- 多路并发拉批次, 每批返回即回调 (调用方边取边筛);
- 单批失败立即重试 1 次; 含未知代码 (code=1002) 的批次二分隔离坏代码, 不连坐整批。
"""
from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

AUCTION_PATH = "/api/a-share/auction/snapshot"
BATCH_SIZE = 100
CONCURRENCY = 16
REQUEST_TIMEOUT_S = 5.0
RETRY_DELAY_S = 0.3


class AuctionSourceError(RuntimeError):
    pass


def fuyao_available() -> tuple[bool, str]:
    """fuyao 插件已加载且配置了 Key 才可用; 否则 fail-closed, 不换用其他数据源。"""
    try:
        from app.data_providers import custom as custom_sources
        from app.plugins.fuyao.provider import availability

        if not custom_sources.is_custom_provider("fuyao"):
            return False, "fuyao 数据源插件未加载"
        return availability()
    except Exception as exc:  # noqa: BLE001 — 插件缺失按不可用处理
        return False, f"fuyao 数据源不可用: {exc}"


def _make_client():
    from app.plugins.fuyao.client import FuyaoClient
    from app.plugins.fuyao.provider import get_api_key

    class _AuctionClient(FuyaoClient):
        def auction_snapshot(self, thscodes: list[str], stage: str = "final") -> dict:
            return self._get(AUCTION_PATH, {"thscodes": ",".join(thscodes), "stage": stage})

    key = get_api_key()
    if not key:
        raise AuctionSourceError("未配置 fuyao API Key")
    # httpx 默认连接池 100 连接 / 20 keep-alive, 足够 16 路并发
    return _AuctionClient(api_key=key, timeout=REQUEST_TIMEOUT_S)


def is_a_share_stock(symbol: str) -> bool:
    """A 股正股代码 (排除指数 / ETF / 可转债等)。"""
    if "." not in symbol:
        return False
    code, market = symbol.upper().split(".", 1)
    if len(code) != 6 or not code.isdigit():
        return False
    if market == "SH":
        return code.startswith(("60", "68"))
    if market == "SZ":
        return code.startswith(("00", "30"))
    if market == "BJ":
        return code.startswith(("4", "8", "92"))
    return False


def select_probe_codes(codes: list[str], limit: int = BATCH_SIZE) -> list[str]:
    """选取沪深混合的探测样本 (各取最多一半), 避免仅看深市前 100 只误判全市场就绪。"""
    if len(codes) <= limit:
        return list(codes)
    half = max(1, limit // 2)
    sh = [c for c in codes if c.endswith(".SH")][:half]
    sz = [c for c in codes if c.endswith(".SZ")][:half]
    chosen = sh + sz
    if len(chosen) < limit:
        seen = set(chosen)
        for c in codes:
            if c not in seen:
                chosen.append(c)
                seen.add(c)
                if len(chosen) >= limit:
                    break
    return chosen


@dataclass
class FetchResult:
    rows: list[dict[str, Any]] = field(default_factory=list)
    timestamp_ms: int = 0
    auction_phase: str = ""
    data_status: str = ""
    failed_batches: int = 0
    total_batches: int = 0
    dropped_codes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _error_code(exc: Exception) -> str:
    return str(getattr(exc, "code", "") or "")


class AuctionFetcher:
    """线程安全; 一个实例复用一个 HTTP 连接池。"""

    def __init__(self, client_factory: Callable[[], Any] = _make_client) -> None:
        self._factory = client_factory
        self._client: Any = None
        self._lock = threading.Lock()
        self._meta_lock = threading.Lock()
        self._bad_codes: set[str] = set()

    def client(self) -> Any:
        with self._lock:
            if self._client is None:
                self._client = self._factory()
            return self._client

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                with contextlib.suppress(Exception):
                    self._client.close()
                self._client = None

    # ------------------------------------------------------------ universe
    def load_universe(self) -> list[str]:
        """fuyao 自己的全市场行情快照给出代码表 (一次请求), 只留 A 股正股。"""
        rows, _ = self.client().snapshot_all()
        codes = {
            str(r.get("thscode") or "").strip().upper()
            for r in rows if isinstance(r, dict)
        }
        return sorted(c for c in codes if is_a_share_stock(c))

    # ------------------------------------------------------------ probe
    def probe(self, codes: list[str], stage: str = "final") -> dict[str, Any]:
        """取一小批看竞价阶段与数据状态, 返回 data 容器。"""
        return self.client().auction_snapshot(codes[:BATCH_SIZE], stage)

    # ------------------------------------------------------------ batches
    def _fetch_batch(self, codes: list[str], stage: str, out: FetchResult,
                     depth: int = 0) -> list[dict[str, Any]]:
        client = self.client()
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                data = client.auction_snapshot(codes, stage)
                with self._meta_lock:
                    self._record_meta(data, out)
                items = data.get("item") if isinstance(data, dict) else None
                return items if isinstance(items, list) else []
            except Exception as exc:  # noqa: BLE001 — 单批失败不拖垮整体
                last_exc = exc
                if _error_code(exc) == "1002":
                    break
                if attempt == 0:
                    time.sleep(RETRY_DELAY_S)
        if last_exc is not None and _error_code(last_exc) == "1002":
            if len(codes) == 1:
                with self._meta_lock:
                    self._bad_codes.add(codes[0])
                    out.dropped_codes.append(codes[0])
                return []
            mid = len(codes) // 2
            return (
                self._fetch_batch(codes[:mid], stage, out, depth + 1)
                + self._fetch_batch(codes[mid:], stage, out, depth + 1)
            )
        raise AuctionSourceError(str(last_exc))

    @staticmethod
    def _record_meta(data: Any, out: FetchResult) -> None:
        if not isinstance(data, dict):
            return
        if not out.timestamp_ms:
            try:
                out.timestamp_ms = int(data.get("timestamp") or 0)
            except (TypeError, ValueError):
                out.timestamp_ms = 0
        out.auction_phase = out.auction_phase or str(data.get("auction_phase") or "")
        out.data_status = out.data_status or str(data.get("data_status") or "")

    def fetch_all(
        self,
        codes: list[str],
        *,
        stage: str = "final",
        on_batch: Callable[[list[dict[str, Any]]], None] | None = None,
        concurrency: int = CONCURRENCY,
    ) -> FetchResult:
        """并发拉全部批次; 每批原始 item 列表交给 ``on_batch`` (在调用线程内串行回调)。"""
        wanted = [c for c in codes if c not in self._bad_codes]
        batches = [wanted[i:i + BATCH_SIZE] for i in range(0, len(wanted), BATCH_SIZE)]
        out = FetchResult(total_batches=len(batches))
        if not batches:
            return out
        with ThreadPoolExecutor(max_workers=max(1, concurrency),
                                thread_name_prefix="auction-surge-fetch") as pool:
            futures = {pool.submit(self._fetch_batch, b, stage, out): b for b in batches}
            for fut in as_completed(futures):
                try:
                    items = fut.result()
                except Exception as exc:  # noqa: BLE001
                    out.failed_batches += 1
                    if len(out.errors) < 5:
                        out.errors.append(str(exc))
                    continue
                out.rows.extend(items)
                if on_batch is not None and items:
                    on_batch(items)
        return out
