"""竞价异动 HTTP 接口 (``/api/extensions/custom.auction_surge/*``)。"""
from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict

from .fields import field_meta
from .fuyao_auction import fuyao_available
from .scanner import ScanBusyError
from .service import AuctionSurgeService
from .strategy import NUMERIC_OPS, OP_LABELS, STRING_OPS

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auto_enabled: bool | None = None
    strategy_id: str | None = None


class ScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    force: bool = False


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strategy: dict[str, Any]
    date: str | None = None


class BacktestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strategy: dict[str, Any]
    days: int = 232


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    if not _DATE_RE.match(value):
        raise HTTPException(400, "日期格式应为 YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(400, "日期无效") from exc


def build_router(prefix: str, extension_id: str,
                 get_service: Callable[[], AuctionSurgeService | None]) -> APIRouter:
    router = APIRouter(prefix=prefix, tags=["ext-auction-surge"])

    def svc() -> AuctionSurgeService:
        service = get_service()
        if service is None:
            raise HTTPException(503, "竞价异动扩展尚未就绪, 请稍后刷新")
        return service

    @router.get("/meta")
    def meta() -> dict[str, Any]:
        s = svc()
        ok, msg = fuyao_available()
        return {
            "fields": field_meta(),
            "ops": {"numeric": list(NUMERIC_OPS), "string": list(STRING_OPS),
                    "labels": OP_LABELS},
            "settings": s.store.load_settings(),
            "fuyao": {"available": ok, "message": msg},
            "scheduler_running": s.scheduler.running,
        }

    @router.get("/settings")
    def get_settings() -> dict[str, Any]:
        return svc().store.load_settings()

    @router.put("/settings")
    def put_settings(body: SettingsPatch) -> dict[str, Any]:
        try:
            return svc().store.save_settings(body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    # ---------------------------------------------------------- strategies
    @router.get("/strategies")
    def list_strategies() -> dict[str, Any]:
        s = svc()
        return {"items": s.store.list_strategies(),
                "current": s.store.load_settings()["strategy_id"]}

    @router.post("/strategies")
    def create_strategy(body: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        raw = dict(body)
        raw["id"] = raw.get("id") or f"user_{uuid.uuid4().hex[:8]}"
        try:
            return svc().store.upsert_strategy(raw, create=True)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.put("/strategies/{strategy_id}")
    def update_strategy(strategy_id: str,
                        body: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        try:
            return svc().store.upsert_strategy(body, strategy_id=strategy_id)
        except KeyError as exc:
            raise HTTPException(404, f"策略不存在: {strategy_id}") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.delete("/strategies/{strategy_id}")
    def delete_strategy(strategy_id: str) -> dict[str, Any]:
        try:
            svc().store.delete_strategy(strategy_id)
        except KeyError as exc:
            raise HTTPException(404, f"策略不存在: {strategy_id}") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True}

    @router.post("/strategies/{strategy_id}/reset")
    def reset_strategy(strategy_id: str) -> dict[str, Any]:
        try:
            return svc().store.reset_preset(strategy_id)
        except KeyError as exc:
            raise HTTPException(404, "只有预设策略可以恢复默认") from exc

    @router.post("/strategies/preview")
    def preview(body: PreviewRequest) -> dict[str, Any]:
        try:
            return svc().preview(body.strategy, _parse_date(body.date))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.post("/strategies/backtest")
    def backtest(body: BacktestRequest) -> dict[str, Any]:
        try:
            days = max(30, min(500, int(body.days)))
            return svc().backtest(body.strategy, max_days=days)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    # ---------------------------------------------------------- data
    @router.get("/dates")
    def dates() -> dict[str, Any]:
        return {"items": svc().dates()}

    @router.get("/picks")
    def picks(
        date_: str | None = Query(None, alias="date"),
        strategy_id: str | None = None,
        recompute: bool = False,
    ) -> dict[str, Any]:
        try:
            return svc().picks(_parse_date(date_), strategy_id, recompute=recompute)
        except KeyError as exc:
            raise HTTPException(404, f"策略不存在: {strategy_id}") from exc

    # ---------------------------------------------------------- scan
    @router.get("/scan/status")
    def scan_status() -> dict[str, Any]:
        s = svc()
        return {**s.scanner.status(), "busy": s.scanner.busy}

    @router.post("/scan")
    def scan(body: ScanRequest) -> dict[str, Any]:
        try:
            return svc().start_manual_scan(force=body.force)
        except ScanBusyError as exc:
            raise HTTPException(409, "扫描进行中, 请稍候") from exc

    # ---------------------------------------------------------- export / share
    @router.get("/export.csv")
    def export_csv(
        start: str | None = None,
        end: str | None = None,
        strategy_id: str | None = None,
        recompute: bool = False,
    ) -> Response:
        try:
            text = svc().export_csv(_parse_date(start), _parse_date(end), strategy_id,
                                    recompute=recompute)
        except KeyError as exc:
            raise HTTPException(404, f"策略不存在: {strategy_id}") from exc
        name = f"auction-surge-{start or 'all'}-{end or 'latest'}.csv"
        return Response(
            content=text.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @router.get("/share/package")
    def share_package() -> Response:
        from .share import ShareUnavailableError, build_package

        s = svc()
        try:
            filename, payload = build_package(extension_id, s.store.list_strategies())
        except ShareUnavailableError as exc:
            raise HTTPException(501, f"无法生成扩展包: {exc}") from exc
        return Response(
            content=payload,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return router
