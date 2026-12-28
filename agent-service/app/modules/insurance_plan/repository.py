from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import insert

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.insurance_plan.models import (
    InsurancePlan,
    InsurancePlanItem,
)
from app.modules.insurance_plan.schemas import InsurancePlanCreate


class InsurancePlanRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        user_id: int,
        data: InsurancePlanCreate,
        plan_id: UUID | None = None,
    ) -> InsurancePlan:
        # 1.计算方案年缴总预算
        item_budgets = [
            item.annual_premium_budget
            for item in data.items
            if item.annual_premium_budget is not None
        ]
        annual_premium_budget = (
            sum(item_budgets, Decimal("0"))
            if item_budgets
            else None
        )

        # 2.保存保险方案
        plan_id = plan_id or uuid4()
        statement = insert(InsurancePlan).values(
            id=plan_id,
            user_id=user_id,
            plan_name=data.plan_name,
            summary=data.summary,
            insured_profile=data.insured_profile,
            annual_premium_budget=annual_premium_budget,
        )
        # 重试命中原方案时复用主记录，避免重复写入明细。
        plan = await self.session.scalar(
            statement.on_conflict_do_nothing(index_elements=[InsurancePlan.id]).returning(InsurancePlan)
        )
        if plan is None:
            existing = await self.session.get(InsurancePlan, plan_id)
            if existing is None or existing.user_id != user_id:
                raise ValueError("无法确认已有方案归属")
            return existing

        # 3.保存方案项
        plan_items = [
            InsurancePlanItem(
                plan_id=plan.id,
                product_id=item.product_id,
                priority=item.priority,
                recommendation_reason=item.recommendation_reason,
                annual_premium_budget=item.annual_premium_budget,
            )
            for item in data.items
        ]
        self.session.add_all(plan_items)
        return plan
