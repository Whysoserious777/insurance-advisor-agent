from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import json

from langchain_community.document_loaders import PyPDFLoader
from langchain_core.documents import Document
from langchain_milvus import BM25BuiltInFunction, Milvus
from langchain_ollama import OllamaEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from mineru import MinerU
from pymilvus import Function, FunctionType

from app.core.config import settings


class ClauseSearch:
    """用加权混合检索召回保险条款，再用 Cross-Encoder 精排。"""

    collection_name = "insurance_clause_hybrid"

    def __init__(self) -> None:
        self.store = Milvus(
            OllamaEmbeddings(model="qwen3-embedding:0.6b", dimensions=1024),
            collection_name=self.collection_name,
            connection_args={"uri": settings.rag.milvus_url},
            builtin_function=BM25BuiltInFunction(analyzer_params={"type": "chinese"}),
            vector_field=["dense", "sparse"],
            index_params=[
                {"index_type": "AUTOINDEX", "metric_type": "COSINE", "params": {}},
                {"index_type": "SPARSE_INVERTED_INDEX", "metric_type": "BM25", "params": {}},
            ],
            consistency_level="Strong",
            auto_id=False,
            drop_old=False,
        )

    @staticmethod
    def load_mineru(pdf: Path) -> list[Document]:
        token = settings.rag.mineru_token
        if not token:
            raise ValueError("使用 MinerU 导入时，请先设置 MINERU_TOKEN。")
        with MinerU(token=token) as client:
            result = client.extract(str(pdf), model="pipeline", ocr=True, table=True, language="ch")
        if not result.content_list:
            raise ValueError("MinerU 没有返回带页码的内容块。")

        # 按原始页码合并文字、表格及图注，再交给 LangChain 切片。
        pages: dict[int, list[str]] = {}
        for block in result.content_list:
            page = block.get("page_idx")
            if not isinstance(page, int) or page < 0:
                continue
            fields = ("text", "table_caption", "table_body", "table_footnote", "image_caption")
            fragments = []
            for field in fields:
                value = block.get(field)
                if isinstance(value, str) and value.strip():
                    fragments.append(value.strip())
                elif isinstance(value, list):
                    fragments.extend(item.strip() for item in value if isinstance(item, str) and item.strip())
            if fragments:
                pages.setdefault(page, []).extend(fragments)
        return [
            Document(page_content="\n\n".join(parts), metadata={"page": page})
            for page, parts in sorted(pages.items())
        ]

    def ingest(self, pdf: Path, product_id: str, *, parser: str = "pypdf") -> tuple[str, int]:
        version = sha256(pdf.read_bytes()).hexdigest()
        if parser == "mineru":
            # 两种解析方式会产生不同切片，用单独版本保存。
            version = f"mineru-{version}"
            pages = self.load_mineru(pdf)
        elif parser == "pypdf":
            pages = PyPDFLoader(str(pdf)).load()
        else:
            raise ValueError(f"未知解析方式：{parser}")
        documents = RecursiveCharacterTextSplitter(
            chunk_size=650,
            chunk_overlap=100,
            separators=["\n\n", "\n", "。", "；", "，", ""],
        ).split_documents(pages)
        if not documents:
            raise ValueError("PDF 没有可读取的文字，请先进行 OCR。")

        # 同一产品的同一份文件重复导入时，更新原切片。
        key = sha256(f"{product_id}:{version}".encode()).hexdigest()
        ids = []
        for index, doc in enumerate(documents, 1):
            ids.append(f"{key}:{index}")
            doc.metadata = {
                "product_id": product_id,
                "document_version": version,
                "source": pdf.name,
                "page": doc.metadata["page"] + 1,
            }

        for start in range(0, len(documents), 16):
            batch = documents[start:start + 16]
            batch_ids = ids[start:start + 16]
            if self.store.col is None:
                self.store.add_documents(batch, ids=batch_ids)
            else:
                self.store.upsert(documents=batch, ids=batch_ids)
        return version, len(documents)

    def search(
        self, query: str, product_id: str, version: str | None, *, candidates: int = 12, top_k: int = 3
    ) -> list[tuple[Document, float]]:
        if not 1 <= top_k <= candidates:
            raise ValueError("候选数必须大于等于最终返回条数，且最终返回条数至少为 1。")
        scope = f"product_id == {json.dumps(product_id, ensure_ascii=False)}"
        if version is not None:
            scope += f" and document_version == {json.dumps(version)}"
        # 稠密和 BM25 都按产品及文档版本过滤，再按 0.4 / 0.6 融合。
        hits = self.store.similarity_search_with_score(
            query, k=candidates, fetch_k=candidates, expr=scope,
            ranker_type="weighted", ranker_params={"weights": [0.4, 0.6]},
        )
        if not hits:
            return []

        # Milvus 的模型重排通过混合搜索接口调用。用主键限制范围，
        # 让第二次请求只能给第一阶段的候选打分。
        keys = json.dumps([doc.metadata["pk"] for doc, _ in hits])
        reranker = Function(
            name="dashscope_semantic_ranker",
            input_field_names=["text"],
            function_type=FunctionType.RERANK,
            params={
                "reranker": "model", "provider": "ali", "model_name": "gte-rerank-v2",
                "queries": [query], "max_client_batch_size": 5,
            },
        )
        return self.store.similarity_search_with_score(
            query, k=min(top_k, len(hits)), fetch_k=len(hits),
            expr=f"({scope}) and pk in {keys}", reranker=reranker,
        )


def main() -> None:
    parser = ArgumentParser(description="保险条款导入及加权混合检索")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest", help="将 PDF 导入 Milvus")
    ingest.add_argument("pdf", type=Path)
    ingest.add_argument("--product-id", required=True)
    ingest.add_argument("--parser", choices=("pypdf", "mineru"), default="pypdf")
    search = commands.add_parser("search", help="混合检索并用 DashScope 重排")
    search.add_argument("query")
    search.add_argument("--product-id", required=True)
    search.add_argument("--version", required=True, help="导入时输出的文档版本")
    args = parser.parse_args()

    service = ClauseSearch()
    if args.command == "ingest":
        version, count = service.ingest(args.pdf, args.product_id, parser=args.parser)
        print(f"已导入 {count} 个切片，文档版本为 {version}")
        return

    results = service.search(args.query, args.product_id, args.version)
    for doc, score in results:
        print(f"{doc.metadata['source']} 第 {doc.metadata['page']} 页，重排分数 {score:.4f}")
        print(doc.page_content)
    if not results:
        print("该产品和文档版本下没有检索结果。")


if __name__ == "__main__":
    main()
