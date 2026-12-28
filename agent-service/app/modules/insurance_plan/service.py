from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.modules.product.models import Product

from app.modules.insurance_plan.repository import InsurancePlanRepository
from app.modules.insurance_plan.models import InsurancePlan
from app.modules.insurance_plan.schemas import InsurancePlanCreate


class PlanProductError(ValueError):
    """确认卡中的产品与当前可售产品不一致。"""


class InsurancePlanService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = InsurancePlanRepository(session)

    async def validate_products(self, data: InsurancePlanCreate) -> None:
        ids = {item.product_id for item in data.items}
        if len(ids) != len(data.items):
            raise PlanProductError("方案中有重复产品，请合并后重新提交。")
        # 持有共享行锁到事务结束，避免核验通过后到写入前产品被修改。
        rows = await self.session.execute(
            select(Product.id, Product.name, Product.category)
            .where(Product.id.in_(ids), Product.status == "active")
            .with_for_update(read=True)
        )
        catalog = {row.id: (row.name, row.category) for row in rows}
        for item in data.items:
            if catalog.get(item.product_id) != (item.product_name, item.category):
                raise PlanProductError("产品不可售或名称、险种与编号不符，请重新查询候选产品。")

    async def create_plan(
        self,
        user_id: int,
        data: InsurancePlanCreate,
        plan_id: UUID | None = None,
    ) -> UUID:
        try:
            if plan_id is not None:
                existing = await self.session.get(InsurancePlan, plan_id)
                if existing is not None:
                    if existing.user_id != user_id:
                        raise ValueError("无法确认已有方案归属")
                    return existing.id
            await self.validate_products(data)
            plan = await self.repository.create(
                user_id=user_id,
                data=data,
                plan_id=plan_id,
            )
            await self.session.commit()
            return plan.id
        except Exception:
            await self.session.rollback()
            raise
