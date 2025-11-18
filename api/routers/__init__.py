# -*- coding: utf-8 -*-
"""
多智能体客服系统 - API路由
"""
from .chat import router as chat_router
from .health import router as health_router

__all__ = [
    "chat_router",
    "health_router",
]