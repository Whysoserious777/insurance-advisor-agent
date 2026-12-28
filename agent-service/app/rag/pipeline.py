import asyncio
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from langchain_core.documents import Document
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter
from mineru import MinerU
from sqlalchemy.dialects.postgresql import insert

from app.core.config import settings
from app.infra.database import AsyncSessionFactory
from app.rag.models import ParentChunk
from app.rag.service import ParentClauseSearch


class RAGPipeline:
    def __init__(self, vector_store: ParentClauseSearch) -> None:
        self.store = vector_store.store

    async def ingest_pdf(self, pdf: Path, product_id: int) -> int:
        return await self.ingest_markdown(await asyncio.to_thread(self.parse, pdf), pdf.name, product_id)

    @staticmethod
    def parse(pdf: Path) -> str:
        with MinerU(token=settings.rag.mineru_token) as client:
            result = client.extract(str(pdf), model="pipeline", ocr=True, table=True, language="ch")
        if not result.markdown or not result.markdown.strip():
            raise ValueError("MinerU 未返回条款正文")
        return result.markdown

    async def ingest_markdown(self, markdown: str, filename: str, product_id: int) -> int:
        headers = [("#" * level, f"h{level}") for level in range(1, 7)]
        sections = MarkdownHeaderTextSplitter(headers, strip_headers=False).split_text(markdown)
        splitter = RecursiveCharacterTextSplitter(chunk_size=650, chunk_overlap=100)
        parents, children, ids = [], [], []
        for section_index, section in enumerate(sections):
            # 依据内容生成稳定 ID，失败后可以重试同一次导入。
            parent_id = uuid5(NAMESPACE_URL, f"{product_id}:{filename}:{section_index}:{section.page_content}")
            path = [section.metadata[label] for _, label in headers if label in section.metadata]
            parents.append(dict(id=parent_id, product_id=product_id, clause_name=filename,
                                section_path=path, content=section.page_content))
            for index, chunk in enumerate(splitter.split_text(section.page_content)):
                ids.append(f"{parent_id}:{index}")
                children.append(Document(page_content=chunk, metadata={
                    "parent_id": str(parent_id), "product_id": str(product_id),
                }))
        if not children:
            raise ValueError("没有可导入的条款切片")
        # 先保存父块，避免子块写入后找不到引用正文。
        async with AsyncSessionFactory.begin() as session:
            await session.execute(insert(ParentChunk).on_conflict_do_nothing(index_elements=["id"]), parents)
        for start in range(0, len(children), 16):
            batch, keys = children[start:start + 16], ids[start:start + 16]
            if self.store.col is None:
                await asyncio.to_thread(self.store.add_documents, batch, ids=keys)
            else:
                await asyncio.to_thread(self.store.upsert, documents=batch, ids=keys)
        return len(children)
