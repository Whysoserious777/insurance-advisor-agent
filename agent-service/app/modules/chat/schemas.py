from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class PlanDecision(BaseModel):
    interrupt_id: str = Field(min_length=1, max_length=128)
    action: Literal["approve", "reject"]
    reject_reason: str | None = None


class ChatRequest(BaseModel):
    """基础对话请求"""

    thread_id: UUID
    message: str | None = Field(default=None, min_length=1)
    decision: PlanDecision | None = None

    @model_validator(mode="after")
    def check_input(self):
        if (self.message is None) == (self.decision is None):
            raise ValueError("消息和方案确认结果必须且只能提供一项")
        if self.message is not None and not self.message.strip():
            raise ValueError("消息不能为空")
        return self
