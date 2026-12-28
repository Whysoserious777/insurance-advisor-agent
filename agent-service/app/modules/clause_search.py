"""兼容旧的条款检索导入路径。"""

from app.rag.clause_search import ClauseSearch, main

__all__ = ["ClauseSearch", "main"]

if __name__ == "__main__":
    main()
