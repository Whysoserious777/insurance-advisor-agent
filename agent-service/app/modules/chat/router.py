from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Annotated

from sqlalchemy.ext.asyncio import AsyncSession

from fastapi import APIRouter, Depends, Request, Header
from fastapi.sse import EventSourceResponse, ServerSentEvent
from app.infra.database import get_session
from app.infra.conversation_lock import conversation_lock
from .schemas import ChatRequest
from .service import ChatService

router = APIRouter(prefix="/api/v1/chat", tags=["与AI对话接口"])


def get_chat_service(
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function")
):
    # 1.创建ChatService
    agent = request.app.state.agent
    return ChatService(session, agent)

async def get_chat_stream(
    request: ChatRequest,
    user_id: Annotated[int, Header(alias="x-user-id")],
    service: ChatService = Depends(get_chat_service),
) -> AsyncIterator[AsyncIterator[ServerSentEvent]]:
    # 请求级依赖覆盖完整流，校验及恢复中断都在同一把锁内。
    async with conversation_lock(request.thread_id):
        async with aclosing(await service.stream_chat(user_id, request)) as stream:
            yield stream


@router.post("", response_class=EventSourceResponse)
async def chat(
    stream: Annotated[AsyncIterator[ServerSentEvent], Depends(get_chat_stream)],
) -> AsyncIterator[ServerSentEvent]:
    async for sse in stream:
        yield sse
