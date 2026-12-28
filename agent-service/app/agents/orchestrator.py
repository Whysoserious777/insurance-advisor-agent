import json

from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from app.agents.chitchat import init_chitchat_agent
from app.agents.insurance_advisor import init_insurance_agent
from app.agents.intent_router import IntentRouter
from app.agents.schemas import InsuranceAgentContext, InsuranceAgentState
from app.core.config import settings


def collect_sources(state: InsuranceAgentState):
    # 从本轮工具结果恢复来源，与回答一起进入检查点，兼容中断后继续生成。
    sources = {}
    updates = {}
    turn = []
    for message in reversed(state["messages"]):
        if isinstance(message, HumanMessage):
            break
        turn.append(message)
    for message in reversed(turn):
        if isinstance(message, ToolMessage) and message.name == "query_product_clause":
            try:
                data = json.loads(message.text)
            except ValueError:
                continue
            if isinstance(data, dict):
                sources.update(data)
        elif isinstance(message, AIMessage) and message.text and message.id and sources:
            updates[message.id] = dict(sources)
    return {"additional_info": updates}


def init_insurance_orchestrator(checkpointer):
    model = init_chat_model(
        model=settings.llm.chat_model, model_provider="deepseek", api_key=settings.llm.api_key,
        extra_body={"thinking": {"type": "disabled"}},
    )
    router = IntentRouter(model)

    async def route(state: InsuranceAgentState):
        result = await router.route(state)
        previous = state.get("active_workflow")
        update = {"previous_workflow": previous}
        if isinstance(result, str):
            update.update(active_workflow="chitchat", messages=[AIMessage(result)])
            return Command(update=update, goto=END)
        update["active_workflow"] = result.intent
        if result.intent != "chitchat" or previous != "chitchat":
            update["chitchat_count"] = 0
        return Command(update=update, goto=result.intent)

    def fixed_reply(text):
        def respond(state: InsuranceAgentState):
            return {"messages": [AIMessage(text)]}
        return respond

    builder = StateGraph(InsuranceAgentState, context_schema=InsuranceAgentContext)
    builder.add_node("route", route)
    builder.add_edge(START, "route")
    builder.add_node("chitchat", init_chitchat_agent(model))
    builder.add_edge("chitchat", END)
    builder.add_node("recommendation_plan", init_insurance_agent())
    builder.add_node("collect_sources", collect_sources)
    builder.add_edge("recommendation_plan", "collect_sources")
    builder.add_edge("collect_sources", END)
    for name, reply in {
        "claim": "当前还不能办理报案或查询理赔进度，请联系承保公司的理赔服务渠道。",
        "human_handoff": "当前还不能直接转接人工，请通过承保公司的官方客服渠道联系人工。",
        "fallback": "请再说明一下，您想了解产品条款、推荐方案，还是咨询理赔办理？",
    }.items():
        builder.add_node(name, fixed_reply(reply))
        builder.add_edge(name, END)
    return builder.compile(checkpointer=checkpointer)
