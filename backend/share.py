"""页面「分享扩展包」: 把当前运行的扩展 + 用户策略重新打成 tick-extension-package v1。

运行形态 (扩展包安装后)::

    <version_dir>/extension.yaml
    <version_dir>/backend/*.py          ← 本文件所在目录
    <version_dir>/frontend/extension.mjs

开发形态 (独立项目)::

    <project>/extension.yaml
    <project>/backend/*.py
    <project>/frontend/dist/extension.mjs   (需先 pnpm build)

分享包版本 = 当前版本 + ``+share.<时间戳>``, 内容不同版本必不同, 且高于当前版本。
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import yaml
from app.market_time import cn_now

_BACKEND_DIR = Path(__file__).resolve().parent
_ROOT = _BACKEND_DIR.parent
_ENTRY_SHIM = (
    '"""tick-extension-package 入口: 转发包内 __init__ 的注册契约。"""\n'
    "from . import EXTENSION_API_VERSION, EXTENSION_ID, setup, startup  # noqa: F401\n"
)


class ShareUnavailableError(RuntimeError):
    pass


def _manifest() -> dict:
    path = _ROOT / "extension.yaml"
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ShareUnavailableError(f"读取 extension.yaml 失败: {exc}") from exc
    if not isinstance(doc, dict) or not doc.get("version"):
        raise ShareUnavailableError("extension.yaml 缺少 version")
    return doc


def _backend_files() -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for path in sorted(_BACKEND_DIR.glob("*.py")):
        files[f"backend/{path.name}"] = path.read_bytes()
    files.setdefault("backend/extension.py", _ENTRY_SHIM.encode("utf-8"))
    return files


def _frontend_bundle() -> bytes:
    for candidate in (_ROOT / "frontend" / "extension.mjs",
                      _ROOT / "frontend" / "dist" / "extension.mjs"):
        if candidate.is_file():
            return candidate.read_bytes()
    raise ShareUnavailableError("找不到页面产物 frontend/extension.mjs (开发环境请先 pnpm build)")


def build_package(extension_id: str, strategies: list[dict]) -> tuple[str, bytes]:
    """返回 (文件名, ZIP 字节)。"""
    manifest = _manifest()
    if manifest.get("id") != extension_id:
        raise ShareUnavailableError("extension.yaml 的 id 与运行中的扩展不一致")
    manifest["frontend"] = "frontend/extension.mjs"
    files = _backend_files()
    files["backend/seed_strategies.json"] = json.dumps(
        {"version": 1, "items": strategies}, ensure_ascii=False, indent=1,
    ).encode("utf-8")
    files["frontend/extension.mjs"] = _frontend_bundle()

    # 时间戳保证新包高于旧包; 内容摘要保证同一秒内不同内容也不会撞版本
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode())
        digest.update(hashlib.sha256(files[name]).digest())
    base = str(manifest["version"]).split("+", 1)[0]
    manifest["version"] = f"{base}+share.{cn_now():%Y%m%d%H%M%S}.{digest.hexdigest()[:8]}"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("extension.yaml", yaml.safe_dump(manifest, allow_unicode=True,
                                                     sort_keys=False))
        for name, payload in files.items():
            zf.writestr(name, payload)
    return f"auction-surge-{manifest['version'].replace('+', '_')}.zip", buf.getvalue()
