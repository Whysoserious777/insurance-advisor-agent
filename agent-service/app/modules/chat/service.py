import asyncio
from collections.abc import AsyncIterator
from contextlib import aclosing

from fastapi import HTTPException
from fastapi.sse import ServerSentEvent
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.stream import CustomTransformer
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import InsuranceAgentContext
from app.core.logging import get_logger
from app.modules.chat_thread.schemas import pending_plan
from app.modules.chat.schemas import ChatRequest
from app.modules.chat_thread.exceptions import ChatThreadNotFoundError
from app.modules.chat_thread.repository import ChatThreadRepository

logger = get_logger(__name__)


class ChatService:
    def __init__(self, session: AsyncSession, agent: CompiledStateGraph):
        self.repository = ChatThreadRepository(session)
        self.agent = agent

    async def stream_chat(
        self,
        user_id: int,
        request: ChatRequest,
    ) -> AsyncIterator[ServerSentEvent]:
        # 1.校验会话是否属于当前用户
        thread = await self.repository.find_owned(
            request.thread_id,
            user_id,
        )
        if thread is None:
            raise ChatThreadNotFoundError

        config = {"configurable": {"thread_id": str(request.thread_id)}}
        snapshot = await self.agent.aget_state(config)
        if request.decision:
            if not snapshot.interrupts:
                raise HTTPException(409, "当前没有待确认的方案，请刷新会话")
            pending = snapshot.interrupts[0]
            if pending.id != request.decision.interrupt_id:
                raise HTTPException(409, "该方案已过期，请查看当前待确认方案")
            payload = Command(resume={pending.id: request.decision.model_dump()})
        else:
            if snapshot.interrupts:
                raise HTTPException(409, "请先确认或取消当前方案")
            payload = {"messages": [HumanMessage(content=request.message)]}
        return self._stream_reply(user_id, payload, config)

    async def _stream_reply(
        self, user_id: int, payload: dict | Command, config: dict
    ) -> AsyncIterator[ServerSentEvent]:
        try:
            async with aclosing(self._agent_events(user_id, payload, config)) as events, asyncio.timeout(180):
                async for event in events:
                    yield event
        except TimeoutError:
            logger.exception("咨询超时", **config["configurable"])
            yield ServerSentEvent(event="error", data={
                "code": "AGENT_TIMEOUT", "message": "回复超时，请刷新会话查看处理结果。",
            })
        except Exception:
            logger.exception("咨询执行失败", **config["configurable"])
            yield ServerSentEvent(event="error", data={
                "code": "AGENT_EXECUTION_ERROR", "message": "回复中断，请刷新会话后重试。",
            })

    async def _agent_events(
        self, user_id: int, payload: dict | Command, config: dict
    ) -> AsyncIterator[ServerSentEvent]:

        # 2.1.准备Agent输入
        context = InsuranceAgentContext(user_id=user_id)

        # 2.2.使用v3协议获取异步事件流
        stream = await self.agent.astream_events(
            payload,
            config,
            context=context,
            version="v3",
            transformers=[CustomTransformer],
        )

        # 主图固定回复和子图模型增量共用一个事件流。
        async with stream:
            async for event in self._parse_events(stream):
                yield event
        snapshot = await self.agent.aget_state(config)
        if snapshot.interrupts:
            yield ServerSentEvent(data=pending_plan(snapshot.interrupts[0]), event="interrupt")
        yield ServerSentEvent(data="[DONE]", event="done")

    @staticmethod
    async def _parse_events(stream):
        async for event in stream:
            data = event["params"]["data"]
            if event["method"] == "messages":
                message, metadata = data
                if "nostream" in metadata.get("tags", []):
                    continue
                if isinstance(message, AIMessage):
                    text = message.text
                elif isinstance(message, dict):
                    delta = message.get("delta", {})
                    text = delta.get("text") if delta.get("type") == "text-delta" else None
                else:
                    continue
                if text:
                    yield ServerSentEvent(data=text, event="message")
            elif event["method"] == "custom" and data.get("type") == "additional_info":
                yield ServerSentEvent(data=data["data"], event="additional_info")
