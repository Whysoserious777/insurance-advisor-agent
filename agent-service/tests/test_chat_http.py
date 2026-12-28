import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langgraph.types import Interrupt

from app.modules.chat.router import router
from app.modules.chat_thread.repository import ChatThreadRepository
from app.modules.chat_thread.router import router as threads


class ChatHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        app.include_router(router)
        app.include_router(threads)
        self.agent = app.state.agent = AsyncMock()
        self.snapshot = SimpleNamespace(interrupts=(), values={})
        self.agent.aget_state.return_value = self.snapshot
        self.entered = asyncio.Event()
        self.second_entered = asyncio.Event()
        self.release = asyncio.Event()
        self.closed = asyncio.Event()
        self.locks = set()

        async def connect(*args, **kwargs):
            # 模拟 PostgreSQL 专用连接的锁归属，不依赖虚拟机。
            owned = set()

            async def acquire(sql, key, **kwargs):
                if key in self.locks:
                    return False
                self.locks.add(key)
                owned.add(key)
                return True

            return SimpleNamespace(fetchval=acquire, terminate=lambda: self.locks.difference_update(owned))

        self.enterContext(patch("app.infra.conversation_lock.asyncpg.connect", connect))
        self.enterContext(patch.object(ChatThreadRepository, "find_owned", return_value=object()))
        self.client = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", headers={"x-user-id": "1"}
        ))
        self.thread = str(uuid4())
        self.agent.astream_events.return_value = self.make_stream()

    def make_stream(self):
        stream = AsyncMock()
        stream.__aiter__.side_effect = self.events
        stream.__aexit__.side_effect = lambda *args: self.closed.set()
        return stream

    async def events(self):
        if self.entered.is_set():
            self.second_entered.set()
        self.entered.set()
        yield {"method": "messages", "params": {"data": [
            {"delta": {"type": "text-delta", "text": "回复"}}, {}
        ]}}
        await self.release.wait()

    async def send(self, thread=None, **body):
        return await self.client.post("/api/v1/chat", json={
            "thread_id": thread or self.thread, **(body or {"message": "你好"})
        })

    async def test_lock_spans_stream_and_blocks_same_thread_only(self):
        first = asyncio.create_task(self.send())
        await asyncio.wait_for(self.entered.wait(), 3)
        try:
            self.assertEqual((await self.send()).status_code, 409)
            other = asyncio.create_task(self.send(str(uuid4())))
            await asyncio.wait_for(self.second_entered.wait(), 3)
            self.assertEqual(len(self.locks), 2)
        finally:
            self.release.set()
        for response in await asyncio.gather(first, other):
            self.assertEqual(response.status_code, 200)
            self.assertIn("event: message", response.text)
            self.assertIn("event: done", response.text)
        self.assertFalse(self.locks)

    async def test_cancel_closes_stream_and_releases_lock(self):
        request = asyncio.create_task(self.send())
        await asyncio.wait_for(self.entered.wait(), 3)
        request.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await request
        self.assertTrue(self.closed.is_set())
        self.assertFalse(self.locks)

    async def test_history_and_confirmation_use_same_interrupt(self):
        self.snapshot.interrupts = (Interrupt(value={"plan": {}}, id="current"),)
        history = await self.client.get(f"/api/v1/chat-threads/{self.thread}/messages")
        self.assertEqual(history.json()["interrupt"]["interrupt_id"], "current")
        self.assertEqual((await self.send()).status_code, 409)
        stale = await self.send(decision={"action": "approve", "interrupt_id": "old"})
        self.assertEqual(stale.status_code, 409)
        self.agent.astream_events.assert_not_called()
        self.release.set()
        decision = {"action": "reject", "interrupt_id": "current"}
        response = await self.send(decision=decision)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.agent.astream_events.call_args.args[0].resume["current"]["action"], "reject")
        self.assertFalse(self.locks)

    async def test_failure_has_no_success_marker(self):
        self.agent.astream_events.side_effect = TimeoutError
        with patch("app.modules.chat.service.logger"):
            response = await self.send()
        self.assertIn("AGENT_TIMEOUT", response.text)
        self.assertNotIn("event: done", response.text)
        self.assertFalse(self.locks)
