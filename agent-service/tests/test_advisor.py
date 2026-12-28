import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agents.context import advisor_messages
from app.agents.insurance_advisor import init_insurance_agent
from app.agents.schemas import InsuranceAgentContext
from app.agents.tools import known_products, query_product_clause
from app.modules.insurance_plan.schemas import InsurancePlanCreate
from app.modules.insurance_plan.service import InsurancePlanService, PlanProductError


def tool_call(name, args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": uuid4().hex}])


class ScriptedModel(BaseChatModel):
    replies: list[AIMessage]

    @property
    def _llm_type(self):
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=self.replies.pop(0))])

    async def _agenerate(self, messages, **kwargs):
        return self._generate(messages)


class AdvisorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.plan = {"plan_name": "测试方案", "items": [
            {"product_id": 3, "product_name": "产品甲", "category": "medical"}
        ]}
        self.catalog = [{"id": 3, "name": "产品甲", "category": "medical"}]
        self.config = {"configurable": {"thread_id": uuid4().hex}}
        self.context = InsuranceAgentContext(user_id=1)

    async def propose(self):
        model = ScriptedModel(replies=[
            tool_call("query_candidate_products", {"categories": ["medical"]}),
            tool_call("save_insurance_plan", {"plan": self.plan}),
            AIMessage("完成"),
        ])
        with patch("app.agents.insurance_advisor.init_chat_model", return_value=model):
            self.agent = init_insurance_agent(InMemorySaver())
        with patch("app.agents.tools.ProductService.list_candidates", return_value=self.catalog):
            return await self.agent.ainvoke({"messages": [HumanMessage("推荐方案")]},
                                            self.config, context=self.context)

    async def test_approve(self):
        state = await self.propose()
        pending = state["__interrupt__"][0]
        decision = {"action": "approve", "interrupt_id": pending.id}
        with patch.object(InsurancePlanService, "create_plan", return_value=uuid4()) as save:
            await self.agent.ainvoke(Command(resume={pending.id: decision}),
                                     self.config, context=self.context)
            save.assert_awaited_once()
            self.assertEqual(save.await_args.kwargs["user_id"], 1)

    async def test_reject(self):
        state = await self.propose()
        pending = state["__interrupt__"][0]
        with patch.object(InsurancePlanService, "create_plan") as save:
            await self.agent.ainvoke(Command(resume={pending.id: {"action": "reject"}}),
                                     self.config, context=self.context)
            save.assert_not_called()

    async def test_wrong_name_cannot_reach_confirmation(self):
        self.plan["items"][0]["product_name"] = "产品乙"
        state = await self.propose()
        self.assertFalse(state.get("__interrupt__"))
        self.assertIn("未提交", state["messages"][-2].text)

    async def test_product_changed_after_approval(self):
        session = AsyncMock()
        session.execute.return_value = [SimpleNamespace(id=3, name="产品乙", category="medical")]
        service = InsurancePlanService(session)
        with patch.object(service.repository, "create") as create:
            with self.assertRaises(PlanProductError):
                await service.create_plan(1, InsurancePlanCreate(**self.plan))
            create.assert_not_called()
            session.rollback.assert_awaited_once()

    async def test_unverified_id_is_blocked(self):
        runtime = SimpleNamespace(state={"messages": [HumanMessage('{"id":3}')]})
        result = await query_product_clause.coroutine("等待期", 3, runtime)
        self.assertIn("核实产品编号", result)

    def test_context_keeps_product_and_current_evidence(self):
        find = tool_call("query_candidate_products", {})
        product = ToolMessage(content='[{"id":3,"name":"甲","description":"长文"}]',
                              tool_call_id=find.tool_calls[0]["id"], name="query_candidate_products")
        query = tool_call("query_product_clause", {"product_id": 3})
        evidence = ToolMessage(content='{"ref-1":{"product_id":3,"clause_name":"甲条款","content":"原文"}}',
                               tool_call_id=query.tool_calls[0]["id"],
                               name="query_product_clause")
        history = [HumanMessage("之前"), find, product, query, evidence, AIMessage("回答"),
                   HumanMessage("现在"), query, evidence]
        view = advisor_messages(history)
        self.assertEqual(view[-3:], history[-3:])
        self.assertEqual(known_products(view)[3]["name"], "甲")
        self.assertNotIn("长文", str(view))
        self.assertIn("长文", product.text)
        self.assertNotIn(evidence, view[:-3])
        self.assertIn("甲条款", view[-5].text)
        self.assertNotIn("原文", view[-5].text)

    def test_history_window_ignores_unfinished_calls(self):
        messages = [HumanMessage(str(i)) for i in range(10)]
        messages.insert(-1, tool_call("find_clause_product", {"product_name": "甲"}))
        self.assertEqual([msg.text for msg in advisor_messages(messages)], list("123456789"))

    async def test_two_turn_clause_lookup(self):
        model = ScriptedModel(replies=[
            tool_call("query_candidate_products", {"categories": ["medical"]}),
            AIMessage("看看产品甲"), tool_call("query_product_clause", {"query": "等待期", "product_id": 3}),
            AIMessage("查询结束"),
        ])
        with patch("app.agents.insurance_advisor.init_chat_model", return_value=model):
            agent = init_insurance_agent(InMemorySaver())
        with patch("app.agents.tools.ProductService.list_candidates", return_value=self.catalog):
            await agent.ainvoke({"messages": [HumanMessage("推荐")]}, self.config, context=self.context)
        retriever = AsyncMock()
        retriever.retrieve.return_value = [
            SimpleNamespace(id=uuid4(), product_id=pid, clause_name=name, section_path=[], content="原文")
            for pid, name in [(3, "甲条款"), (4, "乙条款")]
        ]
        with patch("app.rag.service.get_clause_retriever", return_value=retriever):
            result = await agent.ainvoke({"messages": [HumanMessage("等待期呢")]},
                                         self.config, context=self.context)
        retriever.retrieve.assert_awaited_once_with("等待期", 3)
        self.assertIn("甲条款", result["messages"][-2].text)
        self.assertNotIn("乙条款", result["messages"][-2].text)
