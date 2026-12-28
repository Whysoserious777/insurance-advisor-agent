from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from app.agents.schemas import InsuranceAgentContext
from app.agents.context import limit_advisor_context
from app.core.config import settings
from app.core.logging import get_logger

from .tools import find_clause_product, query_candidate_products, query_product_clause, save_insurance_plan
logger = get_logger(__name__)



SYSTEM_PROMPT = """
你是“安心保”的智能保险顾问。
你需要使用专业、准确、容易理解的语言回答用户的保险问题。
当信息不足时，应先向用户追问，不要编造保险产品或保障内容。
推荐前先了解用户需求并查询候选产品。形成完整方案后只调用一次保存工具，由确认卡片征求用户意见。
只有工具返回保存成功才能告知已保存。用户拒绝时尊重其决定，本轮不要再次提交。
涉及具体产品的保障、赔付或免责时，使用查询工具返回的真实产品 ID 调用条款工具。
已在本会话唯一确定产品和 ID 时可复用。只有产品名时，先用 find_clause_product 查 ID。
历史回答不能代替条款原文。追问具体条款时也要重新检索，只引用本轮证据。
存在多个候选且无法确定时，先询问用户。没有检索到原文时，如实说明。
引用条款时，在相关句子后使用工具返回的引用编号，格式为 [引用编号]。
"""



def init_insurance_agent(checkpointer: AsyncPostgresSaver | bool = True):
    """初始化保险顾问Agent"""

    # 1.初始化模型
    model = init_chat_model(
        model=settings.llm.chat_model,
        model_provider="deepseek",
        api_key=settings.llm.api_key,
        extra_body={"thinking": {"type": "disabled"}},
    )

    # 2.创建Agent
    agent = create_agent(
        model=model,
        tools=[query_candidate_products, save_insurance_plan, find_clause_product, query_product_clause],
        system_prompt=SYSTEM_PROMPT,
        middleware=[limit_advisor_context],
        checkpointer=checkpointer,
        context_schema=InsuranceAgentContext,    # Context约束
    )
    logger.info("保险顾问Agent初始化成功~✅️")
    return agent
