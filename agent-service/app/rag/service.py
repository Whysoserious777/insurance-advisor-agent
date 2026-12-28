import asyncio
from threading import Lock
from uuid import UUID

from sqlalchemy import select

from app.infra.database import AsyncSessionFactory
from app.rag.clause_search import ClauseSearch
from app.rag.models import ParentChunk


class ParentClauseSearch(ClauseSearch):
    collection_name = "insurance_collection"

    def close(self) -> None:
        """关闭当前进程持有的 Milvus 客户端。"""
        self.store.client.close()

    async def retrieve(self, query: str, product_id: int) -> list[ParentChunk]:
        if self.store.col is None:
            return []
        hits = await asyncio.to_thread(self.search, query, str(product_id), None, top_k=8)
        ids = list(dict.fromkeys(UUID(doc.metadata["parent_id"]) for doc, _ in hits))
        if not ids:
            return []
        async with AsyncSessionFactory() as session:
            rows = await session.scalars(select(ParentChunk).where(
                ParentChunk.id.in_(ids), ParentChunk.product_id == product_id,
            ))
            by_id = {row.id: row for row in rows}
        return [by_id[key] for key in ids if key in by_id][:3]


_retriever: ParentClauseSearch | None = None
_retriever_lock = Lock()


def get_clause_retriever() -> ParentClauseSearch:
    global _retriever
    # 并发的首批请求只创建一个客户端，初始化失败时允许下次重试。
    with _retriever_lock:
        if _retriever is None:
            _retriever = ParentClauseSearch()
        return _retriever


def close_clause_retriever() -> None:
    global _retriever
    with _retriever_lock:
        if _retriever is not None:
            try:
                _retriever.close()
            finally:
                _retriever = None
