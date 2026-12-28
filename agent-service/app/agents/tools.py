from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5
import asyncio
import json
from typing import Annotated, Literal
from pydantic import Field
from langchain_core.messages import AIMessage, ToolMessage

from langchain.tools import ToolRuntime, tool
from langgraph.config import get_stream_writer
from langgraph.types import interrupt
from sqlalchemy import select

from fastapi.encoders import jsonable_encoder
from app.agents.schemas import InsuranceAgentContext
from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory
from app.modules.insurance_plan.schemas import InsurancePlanCreate
from app.modules.insurance_plan.service import InsurancePlanService, PlanProductError
from app.modules.product.service import ProductService
from app.modules.product.models import Product

logger = get_logger(__name__)


@tool
async def find_clause_product(product_name: str) -> list[dict]:
    """按用户提到的产品名称查找候选名称和数据库产品 ID。"""
    if not product_name.strip():
        return []
    async with AsyncSessionFactory() as session:
        rows = await session.execute(
            select(Product.id, Product.name)
            .where(Product.name.icontains(product_name.strip(), autoescape=True))
            .order_by(Product.id).limit(10)
        )
        return [{"id": row.id, "name": row.name} for row in rows]


@tool
async def query_product_clause(
    query: str, product_id: int, runtime: ToolRuntime[InsuranceAgentContext]
) -> str:
    """查询指定产品的条款。产品 ID 必须来自产品查询工具。"""
    if not query.strip() or product_id not in known_products(runtime.state["messages"]):
        return "请提供具体问题，并先用产品查询工具核实产品编号，不要猜测编号。"
    from app.rag.service import get_clause_retriever

    writer = get_stream_writer()
    try:
        retriever = await asyncio.to_thread(get_clause_retriever)
        chunks = await retriever.retrieve(query, product_id)
    except Exception:
        logger.exception("条款检索失败", product_id=product_id)
        return "条款检索暂不可用，请明确告知用户当前无法核对原文。"
    if not chunks:
        return "未查到这款产品的相关条款。"
    sources = {
        f"ref-{chunk.id.hex[:12]}": {
            "product_id": chunk.product_id,
            "clause_name": chunk.clause_name,
            "section_path": chunk.section_path,
            "content": chunk.content,
        }
        for chunk in chunks if chunk.product_id == product_id and chunk.content.strip()
    }
    if not sources:
        return "没有可核实的该产品条款，请告知用户暂时无法核对原文。"
    writer({"type": "additional_info", "data": sources})
    return json.dumps(sources, ensure_ascii=False)


@tool
async def query_candidate_products(
    categories: Annotated[list[Literal["medical", "critical_illness", "life", "accident"]], Field(min_length=1)],
    premium_min: Annotated[Decimal | None, Field(ge=0)] = None,
    limit_per_category: Annotated[int, Field(ge=1, le=20)] = 5,
) -> list[dict]:
    """根据险种和保费条件查询可用于推荐的候选保险产品。

    当用户咨询具体保险产品或需要保险产品推荐时使用。

    Args:
        categories: 产品分类列表，可选值为 medical、
            critical_illness、life、accident。
        premium_min: 最低保费上限，可选参数，只返回最低保费小于该值的产品。
        limit_per_category: 每个险种最多返回的产品数量，可选参数，默认5。
    """

    async with AsyncSessionFactory() as session:
        service = ProductService(session)
        products = await service.list_candidates(
            categories=categories,
            premium_min=premium_min,
            limit_per_category=limit_per_category,
        )
    # 把结果转为JSON返回给LLM，方便LLM阅读
    return jsonable_encoder(products)


def known_products(messages, *, candidates_only=False):
    """只信任本会话产品工具返回的数据，不采信用户或模型自报的编号。"""
    products = {}
    for message in messages:
        if not isinstance(message, ToolMessage) or message.status != "success":
            continue
        if message.name != "query_candidate_products" and (
            candidates_only or message.name != "find_clause_product"
        ):
            continue
        try:
            rows = json.loads(message.text)
        except ValueError:
            continue
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("id"), int) and row.get("name"):
                    products[row["id"]] = row
    return products

@tool
async def save_insurance_plan(
    plan: InsurancePlanCreate,
    runtime: ToolRuntime[InsuranceAgentContext],
) -> dict[str, str]:
    """
    提交方案供当前用户确认，批准后保存。
    当你查询完候选产品后，根据用户画像、候选产品生成保险组合方案，保存到数据库
    """

    messages = runtime.state["messages"]
    last = messages[-1]
    if isinstance(last, AIMessage) and len(last.tool_calls) > 1:
        return {"message": "请先完成查询，再单独提交一份方案供确认。"}
    candidates = known_products(messages, candidates_only=True)
    if len({item.product_id for item in plan.items}) != len(plan.items):
        return {"message": "方案中有重复产品，请合并后再提交。"}
    for item in plan.items:
        row = candidates.get(item.product_id)
        if not row or (row["name"], row.get("category")) != (item.product_name, item.category):
            return {"message": "方案未提交，请查询候选产品并使用返回的原始编号、产品名称和险种。"}

    # 恢复时工具会重新执行，所有写操作都放在确认之后。
    decision = interrupt({
        "plan": plan.model_dump(mode="json"),
        "confirm_info": "是否确认保存这份保险推荐方案？",
        "action": ["approve", "reject"],
    })
    if decision.get("action") != "approve":
        return {"message": "用户取消保存保险方案", "reason": decision.get("reject_reason") or ""}

    # 同一次中断即使被恢复多次，也只能对应一个方案主键。
    key = f"insurance-plan:{runtime.context.user_id}:{decision['interrupt_id']}"
    async with AsyncSessionFactory() as session:
        service = InsurancePlanService(session)
        try:
            plan_id = await service.create_plan(
                user_id=runtime.context.user_id,
                data=plan,
                plan_id=uuid5(NAMESPACE_URL, key),
            )
        except PlanProductError as exc:
            return {"message": f"未保存方案。{exc}"}

    return {
        "plan_id": str(plan_id),
        "message": "保险方案保存成功",
    }
