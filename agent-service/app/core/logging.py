from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import structlog

# 请求上下文变量，用于在同一次请求的所有日志中关联 request_id
_request_id: Any = structlog.contextvars.get_contextvars().get("request_id")


def configure_logging(level: str = "INFO", *, settings: Any = None) -> None:
    """配置控制台 + 文件轮转日志。

    Args:
        level: 日志级别，可选 DEBUG、INFO、WARNING、ERROR、CRITICAL
        settings: LoggingSettings 实例，用于读取文件日志配置；为 None 时仅配置控制台
    """
    log_level = _log_level(level)

    # ---------- 配置 Python 标准 logging ----------
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    root_logger.handlers.clear()

    # 控制台 handler：只负责把 structlog 渲染好的内容原样输出
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(log_level)
    console_handler.setFormatter(logging.Formatter("%(message)s"))
    root_logger.addHandler(console_handler)

    # 文件轮转 handler：把日志写入文件，避免单文件过大
    if settings is not None and getattr(settings, "file_enabled", False):
        log_dir = Path(settings.dir)
        # 确保日志目录存在
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            filename=log_dir / "app.log",
            maxBytes=settings.max_bytes,
            backupCount=settings.backup_count,
            encoding="utf-8",
        )
        file_handler.setLevel(log_level)
        file_handler.setFormatter(logging.Formatter("%(message)s"))
        root_logger.addHandler(file_handler)

    # ---------- 配置 structlog ----------
    processors: list[Any] = [
        # 合并 request_id、conversation_id 等上下文变量
        structlog.contextvars.merge_contextvars,
        # 添加 Logger 名称
        structlog.stdlib.add_logger_name,
        # 添加日志级别
        structlog.stdlib.add_log_level,
        # 添加时间
        structlog.processors.TimeStamper(fmt="%Y-%m-%d %H:%M:%S", utc=False),
        # 允许添加占位符参数
        structlog.stdlib.PositionalArgumentsFormatter(),
        # 渲染 stack_info=True
        structlog.processors.StackInfoRenderer(),
        # 渲染异常堆栈
        structlog.processors.format_exc_info,
    ]

    if settings is not None and getattr(settings, "json_enabled", False):
        # JSON 格式：适合生产环境被 ELK / Loki 等日志系统采集
        processors.append(structlog.processors.JSONRenderer(ensure_ascii=False))
    else:
        # 彩色控制台渲染：开发环境友好
        processors.append(structlog.dev.ConsoleRenderer(colors=True))

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # ---------- 控制第三方库日志数量 ----------
    logging.getLogger("sqlalchemy.engine").setLevel(
        logging.INFO if log_level == logging.DEBUG else logging.WARNING
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """获取 structlog 日志器。"""
    return structlog.get_logger(name)


def bind_request_id(request_id: str) -> None:
    """把 request_id 绑定到当前异步上下文，后续日志会自动带上。"""
    structlog.contextvars.bind_contextvars(request_id=request_id)


def clear_request_id() -> None:
    """请求结束时清理上下文，防止 request_id 泄漏到其他请求。"""
    structlog.contextvars.unbind_contextvars("request_id")


def _log_level(level: str) -> int:
    """将字符串日志级别转换为 logging 常量。"""
    return getattr(logging, level.strip().upper(), logging.INFO)
