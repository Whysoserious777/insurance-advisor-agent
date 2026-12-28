import asyncio
import sys

import uvicorn

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.agents.orchestrator import init_insurance_orchestrator
from app.infra.checkpointer import close_checkpointer, init_checkpointer
from app.core.config import settings
from app.core.exceptions import ApplicationError
from app.core.logging import configure_logging, get_logger

# 项目启动时初始化日志：传入 settings 以启用文件轮转等完整日志管理
configure_logging(settings.logging.level, settings=settings.logging)

logger = get_logger(__name__)


# 生命周期管理：启动时初始化并检查数据库连接池，关闭时释放
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"【{settings.app.name}】应用启动中...")
    from app.infra.database import check_database, close_database
    from app.rag.service import close_clause_retriever

    try:
        await check_database()
        checkpointer = await init_checkpointer()
        app.state.agent = init_insurance_orchestrator(checkpointer)
        yield
    finally:
        logger.info("应用关闭中... ")
        try:
            await asyncio.to_thread(close_clause_retriever)
        finally:
            try:
                await close_checkpointer()
            finally:
                await close_database()


app = FastAPI(
    title=settings.app.name,
    debug=settings.app.debug,
    lifespan=lifespan,
)

# 注册业务路由
from app.modules.product.router import router as product_router  # noqa: E402
from app.modules.chat_thread.router import router as chat_thread_router  # noqa: E402

from app.modules.chat.router import router as chat_router  # noqa: E402

app.include_router(chat_router)
app.include_router(product_router)
app.include_router(chat_thread_router)


# 统一异常处理：所有继承 ApplicationError 的业务异常，按异常自带的 status/code/message 返回
@app.exception_handler(ApplicationError)
async def handle_application_error(
    request: Request,
    exc: ApplicationError,  # 捕获到的异常（用自定义异常基类捕获，所有业务异常都会匹配到）
) -> JSONResponse:
    logger.error(f"处理异常, 请求路径: {request.url}, 异常信息: {exc}")
    return JSONResponse(
        status_code=exc.status_code,  # 异常中自带status
        content={
            "code": exc.code,         # 异常中自带code
            "message": exc.message,   # 异常中自带message
        },
    )


@app.get("/health", summary="健康检测接口")
async def healthy() -> dict:
    logger.info("健康检测接口")
    return {"status": "ok"}


def main():
    # 记录启动日志
    logger.info("agent-service 启动", app_name=settings.app.name)
    # 使用 uvicorn 启动 FastAPI 服务，读取 .env 中配置的主机和端口
    uvicorn.run(
        "app.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=False,
        # Windows 下 Psycopg 异步连接需要 Selector 事件循环
        loop="asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto",
    )


if __name__ == "__main__":
    main()
