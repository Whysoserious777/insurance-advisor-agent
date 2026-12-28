from dataclasses import dataclass
from operator import or_
from typing import Annotated, Literal, NotRequired

from langgraph.graph import MessagesState
from pydantic import BaseModel, Field


Intent = Literal["chitchat", "recommendation_plan", "claim", "human_handoff", "fallback"]


class RouteResult(BaseModel):
    intent: Intent
    reason: str = Field(description="简短的分类依据")


class InsuranceAgentState(MessagesState):
    active_workflow: NotRequired[Intent]
    previous_workflow: NotRequired[Intent | None]
    chitchat_count: NotRequired[int]
    # 按回复 ID 合并各轮来源，避免覆盖旧消息的引用。
    additional_info: Annotated[dict[str, dict], or_]


@dataclass(frozen=True)
class InsuranceAgentContext:
    """保险顾问Agent运行时上下文"""

    user_id: int
