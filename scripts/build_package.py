"""构建 TSP 扩展包 ZIP (tick-extension-package v1)。

    python scripts/build_package.py            # 先 pnpm build 前端, 再打包
    python scripts/build_package.py --skip-frontend

产物: dist/custom.auction_surge-<version>.zip, 在 TSP「设置 → 导入与备份」安装后重启后端。
能导入 TSP 后端 (同级 ../tick-stock-panel/backend 或环境变量 TSP_BACKEND) 时,
会用 TSP 自己的预检再校验一遍; 否则跳过并提示。
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_RE = re.compile(r"^version:\s*['\"]?([^'\"\s#]+)", re.MULTILINE)
ID_RE = re.compile(r"^id:\s*['\"]?([^'\"\s#]+)", re.MULTILINE)
SEMVER_RE = re.compile(r"\d+\.\d+\.\d+(?:[a-zA-Z0-9.+-]*)\Z")


def build_frontend() -> None:
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        sys.exit("找不到 pnpm; 请先安装 pnpm, 或用 --skip-frontend 复用已有 dist")
    subprocess.run([pnpm, "build"], cwd=ROOT / "frontend", check=True)


def collect_files() -> dict[str, bytes]:
    manifest = (ROOT / "extension.yaml").read_bytes()
    bundle = ROOT / "frontend" / "dist" / "extension.mjs"
    if not bundle.is_file():
        sys.exit("缺少 frontend/dist/extension.mjs, 先运行 pnpm build")
    files = {"extension.yaml": manifest, "frontend/extension.mjs": bundle.read_bytes()}
    for path in sorted((ROOT / "backend").glob("*.py")):
        files[f"backend/{path.name}"] = path.read_bytes()
    return files


def tsp_check(data: bytes) -> None:
    default = ROOT.parent / "tick-stock-panel" / "backend"
    tsp_backend = Path(os.environ.get("TSP_BACKEND") or default)
    sys.path.insert(0, str(tsp_backend))
    try:
        from app.extensions.packages import ExtensionPackageStore
    except Exception as exc:  # noqa: BLE001 — 没有 TSP 环境时只提示, 不阻断打包
        print(f"跳过 TSP 预检 (无法导入 TSP 后端: {exc})")
        return
    with tempfile.TemporaryDirectory() as tmp:
        result = ExtensionPackageStore(Path(tmp)).inspect(data)
    if result.get("errors"):
        sys.exit("TSP 预检未通过: " + "；".join(result["errors"]))
    print("TSP 预检通过")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip-frontend", action="store_true", help="不重新构建前端")
    args = parser.parse_args()

    text = (ROOT / "extension.yaml").read_text(encoding="utf-8")
    version_m, id_m = VERSION_RE.search(text), ID_RE.search(text)
    if not version_m or not SEMVER_RE.fullmatch(version_m.group(1)) or not id_m:
        sys.exit("extension.yaml 的 id / version 无效 (version 例: 1.0.0)")
    ext_id, version = id_m.group(1), version_m.group(1)

    if not args.skip_frontend:
        build_frontend()
    files = collect_files()

    out = ROOT / "dist" / f"{ext_id}-{version}.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, payload in files.items():
            zf.writestr(name, payload)
    data = out.read_bytes()
    print(f"已生成 {out} ({len(data) // 1024} KB, {len(files)} 个文件)")
    tsp_check(data)


if __name__ == "__main__":
    main()
