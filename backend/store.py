"""竞价异动扩展的本地存储 (data/user_data/extensions/auction_surge/)。

目录::

    settings.json                    定时开关 / 当前选中策略
    strategies.json                  策略列表 (首次由预设或分享包种子初始化; v2 自动迁移新预设)
    snapshots/<date>.parquet         9:25 全标的竞价快照 (不可变, 重扫需 force)
    snapshots/<date>.meta.json       快照元数据 (阶段 / 条数 / 失败批次 / 耗时)
    picks/<date>.json                当日正式出票记录 (含当时策略定义副本)
    closes/<date>.parquet            15:05 全市场收盘冻结 (T+0 / T+1 计算口径)
    taxonomy/{hy,gn}_<date>.parquet  同花顺行业/概念按内容哈希去重归档 (历史重算防漂移)

所有写入走「临时文件 + os.replace」原子替换。
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import re
import tempfile
import threading
from collections import OrderedDict
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from .fields import SNAPSHOT_STORAGE_FIELDS
from .strategy import (
    DEFAULT_STRATEGY_ID,
    LEGACY_PRESET_IDS,
    PRESET_IDS,
    default_strategies,
    preset_by_id,
    validate_strategy,
)

_DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.(parquet|json)$")
_SNAPSHOT_CACHE_SIZE = 4
_STRATEGIES_VERSION = 5
SEED_FILE = Path(__file__).with_name("seed_strategies.json")

_SNAPSHOT_SCHEMA = {
    name: (pl.Utf8 if dtype == "string" else pl.Float64)
    for name, dtype, _, _ in SNAPSHOT_STORAGE_FIELDS
}


def extension_root(data_dir: Path) -> Path:
    return Path(data_dir) / "user_data" / "extensions" / "auction_surge"


def _taxonomy_entries(tax_dir: Path, kind: str) -> list[tuple[date, Path]]:
    pat = re.compile(rf"^{re.escape(kind)}_(\d{{4}}-\d{{2}}-\d{{2}})\.parquet$")
    try:
        names = os.listdir(tax_dir)
    except OSError:
        return []
    out: list[tuple[date, Path]] = []
    for n in names:
        m = pat.match(n)
        if not m:
            continue
        try:
            d = date.fromisoformat(m.group(1))
        except ValueError:
            continue
        out.append((d, tax_dir / n))
    out.sort(key=lambda x: x[0])
    return out


def archive_taxonomy_file(
    data_dir: Path, kind: str, source_path: Path, target_date: date,
) -> Path | None:
    """按 SHA256 内容去重归档行业/概念表; 仅在 target_date >= 已有最新归档且内容变化时写入。"""
    if not source_path.is_file():
        return None
    tax_dir = extension_root(data_dir) / "taxonomy"
    entries = _taxonomy_entries(tax_dir, kind)
    if entries and target_date < entries[-1][0]:
        return None  # 查看历史日期时不以当前表覆盖历史归档
    try:
        payload = source_path.read_bytes()
    except OSError:
        return None
    digest = hashlib.sha256(payload).hexdigest()
    index_path = tax_dir / "index.json"
    raw_idx = _read_json(index_path)
    idx: dict[str, Any] = dict(raw_idx) if isinstance(raw_idx, dict) else {}
    prev = idx.get(kind) if isinstance(idx.get(kind), dict) else {}
    if prev.get("sha256") == digest and prev.get("date"):
        prev_path = tax_dir / f"{kind}_{prev['date']}.parquet"
        if prev_path.is_file():
            return prev_path
    dest = tax_dir / f"{kind}_{target_date.isoformat()}.parquet"
    try:
        _atomic_write_bytes(dest, payload)
        idx[kind] = {"sha256": digest, "date": target_date.isoformat()}
        _atomic_write_json(index_path, idx)
    except OSError:
        return None
    return dest


def resolve_taxonomy_file(
    data_dir: Path, kind: str, source_path: Path, as_of: date | None = None,
) -> Path:
    """按目标日期解析应读取的行业/概念表: 优先 <= as_of 的最近归档, 无则回退当前源表。"""
    if as_of is not None:
        tax_dir = extension_root(data_dir) / "taxonomy"
        entries = _taxonomy_entries(tax_dir, kind)
        matched = [p for d, p in entries if d <= as_of]
        if matched:
            return matched[-1]
    return source_path


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _atomic_write_json(path: Path, data: Any) -> None:
    _atomic_write_bytes(path, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class AuctionSurgeStore:
    def __init__(self, data_dir: Path) -> None:
        self.root = extension_root(data_dir)
        self.data_dir = Path(data_dir)
        self._lock = threading.RLock()
        self._snapshot_cache: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()

    # ------------------------------------------------------------ settings
    def load_settings(self) -> dict[str, Any]:
        raw = _read_json(self.root / "settings.json")
        raw = raw if isinstance(raw, dict) else {}
        return {
            "auto_enabled": bool(raw.get("auto_enabled", False)),
            "strategy_id": str(raw.get("strategy_id") or DEFAULT_STRATEGY_ID),
        }

    def save_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            current = self.load_settings()
            if "auto_enabled" in patch and patch["auto_enabled"] is not None:
                current["auto_enabled"] = bool(patch["auto_enabled"])
            if patch.get("strategy_id"):
                sid = str(patch["strategy_id"])
                if self.get_strategy(sid) is None:
                    raise ValueError(f"策略不存在: {sid}")
                current["strategy_id"] = sid
            _atomic_write_json(self.root / "settings.json", current)
            return current

    # ------------------------------------------------------------ strategies
    def _seed_strategies(self) -> list[dict[str, Any]]:
        """首次初始化: 分享包自带的种子策略优先, 否则用新版 8 套实证预设。"""
        seed = _read_json(SEED_FILE)
        items = seed.get("items") if isinstance(seed, dict) else None
        out: list[dict[str, Any]] = []
        if isinstance(items, list):
            for raw in items:
                with contextlib.suppress(ValueError):
                    out.append(validate_strategy(raw))
        known = {s["id"] for s in out}
        out.extend(p for p in default_strategies() if p["id"] not in known)
        return out

    def list_strategies(self) -> list[dict[str, Any]]:
        with self._lock:
            path = self.root / "strategies.json"
            raw = _read_json(path)
            items = raw.get("items") if isinstance(raw, dict) else None
            if not isinstance(items, list):
                seeded = self._seed_strategies()
                self._write_strategies(seeded)
                return copy.deepcopy(seeded)
            ver = int(raw.get("version") or 1) if isinstance(raw, dict) else 1
            out = []
            for item in items:
                with contextlib.suppress(ValueError):
                    out.append(validate_strategy(item))
            if ver < _STRATEGIES_VERSION:
                # 预设版本升级: 完整保留用户新建策略, 用最新实证预设替换旧版内置预设
                drop_ids = LEGACY_PRESET_IDS | PRESET_IDS
                custom = [s for s in out if s["id"] not in drop_ids]
                known = {s["id"] for s in custom}
                migrated = custom + [p for p in default_strategies() if p["id"] not in known]
                self._write_strategies(migrated)
                settings = self.load_settings()
                if settings["strategy_id"] in LEGACY_PRESET_IDS:
                    settings["strategy_id"] = DEFAULT_STRATEGY_ID
                    _atomic_write_json(self.root / "settings.json", settings)
                return copy.deepcopy(migrated)
            return out

    def _write_strategies(self, items: list[dict[str, Any]]) -> None:
        _atomic_write_json(
            self.root / "strategies.json",
            {"version": _STRATEGIES_VERSION, "items": items},
        )

    def get_strategy(self, strategy_id: str) -> dict[str, Any] | None:
        for s in self.list_strategies():
            if s["id"] == strategy_id:
                return s
        return None

    def current_strategy(self) -> dict[str, Any]:
        sid = self.load_settings()["strategy_id"]
        s = self.get_strategy(sid)
        if s is not None:
            return s
        items = self.list_strategies()
        return items[0] if items else validate_strategy(preset_by_id(DEFAULT_STRATEGY_ID))

    def upsert_strategy(self, raw: dict[str, Any], *, strategy_id: str | None = None,
                        create: bool = False) -> dict[str, Any]:
        with self._lock:
            s = validate_strategy(raw, strategy_id=strategy_id)
            items = self.list_strategies()
            idx = next((i for i, x in enumerate(items) if x["id"] == s["id"]), None)
            if create and idx is not None:
                raise ValueError(f"策略 ID 已存在: {s['id']}")
            if not create and idx is None:
                raise KeyError(s["id"])
            if idx is None:
                items.append(s)
            else:
                items[idx] = s
            self._write_strategies(items)
            return s

    def delete_strategy(self, strategy_id: str) -> None:
        with self._lock:
            items = self.list_strategies()
            rest = [x for x in items if x["id"] != strategy_id]
            if len(rest) == len(items):
                raise KeyError(strategy_id)
            if not rest:
                raise ValueError("至少保留一个策略")
            self._write_strategies(rest)
            settings = self.load_settings()
            if settings["strategy_id"] == strategy_id:
                settings["strategy_id"] = rest[0]["id"]
                _atomic_write_json(self.root / "settings.json", settings)

    def reset_preset(self, strategy_id: str) -> dict[str, Any]:
        preset = preset_by_id(strategy_id)
        if preset is None:
            raise KeyError(strategy_id)
        with self._lock:
            items = self.list_strategies()
            s = validate_strategy(preset)
            idx = next((i for i, x in enumerate(items) if x["id"] == strategy_id), None)
            if idx is None:
                items.append(s)
            else:
                items[idx] = s
            self._write_strategies(items)
            return s

    # ------------------------------------------------------------ dates
    def _dates_in(self, sub: str) -> list[str]:
        folder = self.root / sub
        try:
            names = os.listdir(folder)
        except OSError:
            return []
        out = set()
        for n in names:
            m = _DATE_FILE_RE.match(n)
            if m and (sub != "snapshots" or m.group(2) == "parquet"):
                out.add(m.group(1))
        return sorted(out)

    def snapshot_dates(self) -> list[str]:
        return self._dates_in("snapshots")

    def picks_dates(self) -> list[str]:
        return self._dates_in("picks")

    def close_dates(self) -> list[str]:
        return self._dates_in("closes")

    # ------------------------------------------------------------ snapshots
    def has_snapshot(self, d: date) -> bool:
        return (self.root / "snapshots" / f"{d.isoformat()}.parquet").is_file()

    def write_snapshot(self, d: date, rows: list[dict[str, Any]], meta: dict[str, Any]) -> None:
        key = d.isoformat()
        df = pl.DataFrame(
            [{name: r.get(name) for name in _SNAPSHOT_SCHEMA} for r in rows],
            schema=_SNAPSHOT_SCHEMA,
            orient="row",
        )
        folder = self.root / "snapshots"
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{key}.", suffix=".parquet", dir=folder)
        os.close(fd)
        try:
            df.write_parquet(tmp)
            os.replace(tmp, folder / f"{key}.parquet")
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        _atomic_write_json(folder / f"{key}.meta.json", meta)
        with self._lock:
            self._snapshot_cache[key] = rows
            self._snapshot_cache.move_to_end(key)
            while len(self._snapshot_cache) > _SNAPSHOT_CACHE_SIZE:
                self._snapshot_cache.popitem(last=False)

    def cache_snapshot(self, d: date, rows: list[dict[str, Any]]) -> None:
        """出票后、落盘前先放进内存, 页面切换策略可立即重算。"""
        with self._lock:
            self._snapshot_cache[d.isoformat()] = rows
            self._snapshot_cache.move_to_end(d.isoformat())
            while len(self._snapshot_cache) > _SNAPSHOT_CACHE_SIZE:
                self._snapshot_cache.popitem(last=False)

    def read_snapshot(self, d: date) -> list[dict[str, Any]] | None:
        key = d.isoformat()
        with self._lock:
            cached = self._snapshot_cache.get(key)
            if cached is not None:
                self._snapshot_cache.move_to_end(key)
                return cached
        path = self.root / "snapshots" / f"{key}.parquet"
        if not path.is_file():
            return None
        try:
            rows = pl.read_parquet(path).to_dicts()
        except Exception:  # noqa: BLE001 — 损坏文件按无快照处理
            return None
        self.cache_snapshot(d, rows)
        return rows

    def read_snapshot_meta(self, d: date) -> dict[str, Any] | None:
        meta = _read_json(self.root / "snapshots" / f"{d.isoformat()}.meta.json")
        return meta if isinstance(meta, dict) else None

    def latest_universe(self) -> list[str]:
        """最近一份快照里的代码 (universe 预热失败时的兜底)。"""
        for key in reversed(self.snapshot_dates()):
            rows = self.read_snapshot(date.fromisoformat(key))
            if rows:
                return [r["thscode"] for r in rows if r.get("thscode")]
        return []

    # ------------------------------------------------------------ picks
    def write_picks(self, d: date, record: dict[str, Any]) -> None:
        _atomic_write_json(self.root / "picks" / f"{d.isoformat()}.json", record)

    def read_picks(self, d: date) -> dict[str, Any] | None:
        raw = _read_json(self.root / "picks" / f"{d.isoformat()}.json")
        return raw if isinstance(raw, dict) else None

    # ------------------------------------------------------------ closes
    def write_closes(self, d: date, rows: list[dict[str, Any]], meta: dict[str, Any]) -> None:
        schema = {"symbol": pl.Utf8, "last_price": pl.Float64, "prev_close": pl.Float64,
                  "pct": pl.Float64}
        df = pl.DataFrame(
            [{k: r.get(k) for k in schema} for r in rows], schema=schema, orient="row",
        )
        folder = self.root / "closes"
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{d.isoformat()}.", suffix=".parquet", dir=folder)
        os.close(fd)
        try:
            df.write_parquet(tmp)
            os.replace(tmp, folder / f"{d.isoformat()}.parquet")
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        _atomic_write_json(folder / f"{d.isoformat()}.meta.json", meta)

    def has_closes(self, d: date) -> bool:
        return (self.root / "closes" / f"{d.isoformat()}.parquet").is_file()

    def read_closes(
        self, d: date, symbols: set[str] | None = None,
    ) -> dict[str, float | None] | None:
        path = self.root / "closes" / f"{d.isoformat()}.parquet"
        if not path.is_file():
            return None
        try:
            lf = pl.scan_parquet(path).select(["symbol", "pct"])
            if symbols is not None:
                lf = lf.filter(pl.col("symbol").is_in(list(symbols)))
            df = lf.collect()
        except Exception:  # noqa: BLE001
            return None
        return dict(zip(df["symbol"].to_list(), df["pct"].to_list(), strict=True))
