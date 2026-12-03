"""tick-extension-package 入口 (extension.yaml: ``backend: backend.extension``)。

实现都在同包 ``__init__``; 这里只转发注册契约, 供宿主按清单导入。
"""
from . import EXTENSION_API_VERSION, EXTENSION_ID, setup, startup  # noqa: F401
