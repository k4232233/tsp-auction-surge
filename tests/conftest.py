"""测试需要 TSP 后端 (``app.*``) 可导入。

TSP 后端目录按顺序取: 环境变量 ``TSP_BACKEND`` → 同级目录 ``../tick-stock-panel/backend``。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TSP_BACKEND = Path(os.environ.get("TSP_BACKEND") or ROOT.parent / "tick-stock-panel" / "backend")

if not (TSP_BACKEND / "app" / "extensions").is_dir():
    raise RuntimeError(f"找不到 TSP 后端: {TSP_BACKEND} (设置环境变量 TSP_BACKEND)")

for path in (str(ROOT), str(TSP_BACKEND)):
    if path not in sys.path:
        sys.path.insert(0, path)
