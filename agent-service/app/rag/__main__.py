import asyncio
from argparse import ArgumentParser
from pathlib import Path

from sqlalchemy import select

from app.infra.database import AsyncSessionFactory, close_database
from app.modules.product.models import Product
from app.rag.pipeline import RAGPipeline
from app.rag.service import ParentClauseSearch


async def ingest(pdf: Path) -> None:
    try:
        async with AsyncSessionFactory() as session:
            ids = (await session.scalars(select(Product.id).where(Product.clause_name == pdf.name))).all()
        if len(ids) != 1:
            raise ValueError(f"条款文件 {pdf.name} 必须在产品目录中匹配到唯一产品，实际匹配 {len(ids)} 个")
        retriever = await asyncio.to_thread(ParentClauseSearch)
        try:
            count = await RAGPipeline(retriever).ingest_pdf(pdf, ids[0])
            print(f"产品 {ids[0]} 已导入 {count} 个子块")
        finally:
            await asyncio.to_thread(retriever.close)
    finally:
        await close_database()


if __name__ == "__main__":
    parser = ArgumentParser(description="通过 MinerU 导入保险条款父子块")
    parser.add_argument("pdf", type=Path)
    asyncio.run(ingest(parser.parse_args().pdf))
