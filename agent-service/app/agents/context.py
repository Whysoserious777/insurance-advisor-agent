import json

from langchain.agents.middleware import wrap_model_call
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage


def advisor_messages(messages, history_turns=8):
    """仅整理发给模型的副本，保留检查点中的原文和引用。"""
    starts = [i for i, msg in enumerate(messages) if isinstance(msg, HumanMessage)]
    if len(starts) < 2:
        return messages
    current = starts[-1]
    history = messages[starts[max(0, len(starts) - history_turns - 1)]:current]
    result = []
    pending = {}
    for msg in history:
        if isinstance(msg, HumanMessage):
            result.append(msg)
            pending = {}
        elif isinstance(msg, AIMessage):
            pending = {call["id"]: call for call in msg.tool_calls}
            if msg.text:
                result.append(AIMessage(content=msg.text))
        elif isinstance(msg, ToolMessage) and msg.tool_call_id in pending:
            # 历史工具调用只保留完整的问答对，避免上次中断留下孤立调用。
            call = pending[msg.tool_call_id]
            if msg.name == "query_product_clause":
                try:
                    sources = json.loads(msg.text)
                except ValueError:
                    continue
                if not isinstance(sources, dict) or not sources:
                    continue
                # 留下上次实际查到的产品，追问时按编号重新检索原文。
                clauses = {str(row["product_id"]): row.get("clause_name")
                           for row in sources.values() if isinstance(row, dict) and "product_id" in row}
                if not clauses:
                    continue
                msg = msg.model_copy(update={"content": json.dumps(
                    {"上次命中的产品编号与条款名": clauses}, ensure_ascii=False
                )})
            if msg.name == "query_candidate_products":
                try:
                    rows = json.loads(msg.text)
                    compact = [{k: row.get(k) for k in ("id", "name", "category", "min_premium")}
                               for row in rows if isinstance(row, dict)]
                except (ValueError, TypeError):
                    continue
                msg = msg.model_copy(update={"content": json.dumps(compact, ensure_ascii=False)})
            result.extend([AIMessage(content="", tool_calls=[call]), msg])
    return result + messages[current:]


@wrap_model_call
async def limit_advisor_context(request, handler):
    return await handler(request.override(messages=advisor_messages(request.messages)))
