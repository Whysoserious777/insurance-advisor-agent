# 安心保 · 保险智能顾问

基于 React、FastAPI、LangChain 和 LangGraph 的保险咨询练习项目，支持多轮对话、产品推荐、条款引用和方案确认。

## 启动

1. 在 deploy 下复制 .env.example 为 .env，填写 PostgreSQL 和 MinIO 密码。复制 milvus/user.yaml.example 为 milvus/user.yaml，填写百炼重排密钥。执行 `docker compose up -d`。初始化 SQL 在首次创建数据卷时执行。
2. 启动 Ollama 并执行 `ollama pull qwen3-embedding:0.6b`。
3. 在 agent-service 下执行 `uv sync`，复制 .env.example 为 .env，配置数据库、Milvus 和 DeepSeek。数据库密码与部署配置保持一致。执行 `uv run python -m app.main`。
4. 在 frontend 下执行 `npm ci` 和 `npm run dev`。打开 http://localhost:5173/ ，后端健康检查为 http://127.0.0.1:8001/health 。

## 条款检索

PDF、向量库数据与本地凭据不随仓库发布。配置 MINERU_TOKEN 并确认文档可上传至 MinerU 云服务后，在 agent-service 下执行 `uv run python -m app.rag "条款路径.pdf"`。此命令要求文件名唯一匹配产品目录。共用同一文件的产品需分别指定产品 ID 调用 RAGPipeline。

PostgreSQL 保存父切片，Milvus 保存子切片。检索按产品过滤，融合稠密向量与 BM25，再使用百炼重排并回查父切片。

## 测试

在 agent-service 下执行 `uv run python -m unittest discover -s tests -v`。当前用户身份使用演示请求头，理赔与人工转接为占位流程，请勿直接用于生产环境。
