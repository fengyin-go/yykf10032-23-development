"""业务路由汇总：证据保全等固定路径放在通用资源路由之前，避免被动态模块名抢先匹配。"""
from __future__ import annotations

from app.routers import evidence, resource

ROUTERS = [evidence, resource]
