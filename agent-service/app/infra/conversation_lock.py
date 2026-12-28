import asyncio
from contextlib import asynccontextmanager
from uuid import UUID

import asyncpg
from fastapi import HTTPException

from app.core.config import settings


# 独立限制长连接数量，给业务查询和检查点连接池留出空间。
_slots = asyncio.Semaphore(settings.db.pool_size + settings.db.max_overflow)


@asynccontextmanager
async def conversation_lock(thread_id: UUID):
    """独占连接持有会话锁，断开连接时 PostgreSQL 自动释放。"""
    if _slots.locked():
        raise HTTPException(503, "咨询服务繁忙，请稍后重试")
    async with _slots:
        connection = await asyncpg.connect(settings.db.checkpoint_url, timeout=5)
        try:
            acquired = await connection.fetchval(
                "SELECT pg_try_advisory_lock(hashtextextended($1, 0))",
                f"insurance-chat:{thread_id}",
                timeout=5,
            )
            if not acquired:
                raise HTTPException(409, "该会话正在处理其他请求，请稍后重试")
            yield
        finally:
            # 专用连接不归还业务池，取消请求时也立即断开。
            connection.terminate()
