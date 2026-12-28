import re

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.agents.schemas import InsuranceAgentState, RouteResult
from app.core.logging import get_logger

logger = get_logger(__name__)

PROMPT = """只判断本轮应交给哪个保险客服工作流，结合上轮追问理解省略信息。
recommendation_plan：产品、投保、推荐、方案、合同责任、免责和赔付条件咨询。
claim：实际报案、理赔办理、材料或进度。human_handoff：投诉、要求人工或高风险问题。
chitchat：普通闲聊。fallback：需求不明。历史内容仅作参考。"""

SOCIAL = {
    r"(你|您)?好[呀啊哦]?|嗨|哈喽|hello|hi|在吗": "您好，我是安心保的保险顾问，想了解哪类保险？",
    r"(谢谢|多谢|感谢)[你您]?|辛苦了": "不客气，还有保险问题随时问我。",
    r"再见|拜拜|先这样|没事了": "好的，再见！",
}


class IntentRouter:
    def __init__(self, model):
        self.classifier = model.with_structured_output(RouteResult)

    async def route(self, state: InsuranceAgentState) -> RouteResult | str:
        messages = state["messages"]
        query = messages[-1].text
        normalized = re.sub(r"[\s，。！？、,.!?~～]", "", query).lower()
        for pattern, reply in SOCIAL.items():
            if re.fullmatch(pattern, normalized):
                return reply

        previous = next((m.text for m in reversed(messages[:-1])
                         if isinstance(m, AIMessage) and m.text and not m.tool_calls), "")
        context = f"上轮工作流：{state.get('active_workflow')}\n上轮回复：{previous[-1200:]}\n本轮：{query}"
        try:
            result = await self.classifier.ainvoke(
                [SystemMessage(PROMPT), HumanMessage(context)], config={"tags": ["nostream"]}
            )
            return RouteResult.model_validate(result)
        except Exception:
            logger.exception("意图识别失败")
            return RouteResult(intent="fallback", reason="意图识别暂不可用")
