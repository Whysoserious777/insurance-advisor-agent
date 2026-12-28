from langchain_core.messages import AIMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from app.agents.schemas import InsuranceAgentState


def init_chitchat_agent(model):
    async def handle_chitchat(state: InsuranceAgentState):
        count = state.get("chitchat_count", 0)
        if count >= 3:
            return {"messages": [AIMessage("我主要协助保险咨询，请告诉我想了解的产品或保障。")]}
        prompt = SystemMessage(
            "你是保险客服，用一两句友好的话回应闲聊，自然引导回保险业务。"
            "不要虚构实时信息或个人经历，也不要提供医疗、法律或投资建议。"
        )
        reply = await model.ainvoke([prompt, state["messages"][-1]])
        return {"messages": [reply], "chitchat_count": count + 1}

    return (
        StateGraph(InsuranceAgentState)
        .add_node("handle_chitchat", handle_chitchat)
        .add_edge(START, "handle_chitchat")
        .add_edge("handle_chitchat", END)
        .compile()
    )
