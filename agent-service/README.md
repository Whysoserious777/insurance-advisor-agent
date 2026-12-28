# 安心保 · Agent 服务

从 [项目启动指南](../README.md) 配好数据库和模型后，在本目录运行 `uv run python -m app.main`。打开 [FastAPI 文档](http://127.0.0.1:8001/docs) 查看请求和响应结构。

## 跟着一次咨询读代码

以「这款保险的身故受益人可以指定多人吗？」为例。用户上一轮已经选定产品。

1. [对话接口](app/modules/chat/router.py) 接收 `POST /api/v1/chat`。同一会话的并发请求通过 [会话锁](app/infra/conversation_lock.py) 协调，避免两条回复同时改写状态。
2. [主图](app/agents/orchestrator.py) 结合 [意图路由](app/agents/intent_router.py) 选择处理流程。[上下文管理](app/agents/context.py) 控制本轮传给模型的历史范围。
3. [顾问工具](app/agents/tools.py) 根据会话中查到的产品定位条款。产品不明确时需要先确认，避免把不同保险的同名条款混在一起。
4. [检索服务](app/rag/service.py) 取回对应章节。回答通过 SSE 逐步返回，前端可以展开引用核对原文。
5. 如果用户进一步要求保存方案，工作流会暂停等待确认。恢复时检查中断标识，避免旧卡片误确认新方案。

## 数据分别存在哪里

| 数据 | 存储位置 | 用途 |
| --- | --- | --- |
| 会话标题、归属、更新时间 | PostgreSQL · chat_threads | 显示左侧会话列表 |
| 消息和工作流状态 | [PostgreSQL Checkpointer](app/infra/checkpointer.py) | 恢复历史和待确认步骤 |
| 产品、方案及明细 | PostgreSQL · products、insurance_plans、insurance_plan_items | 查询产品和保存用户确认的方案 |
| 条款章节和检索子块 | PostgreSQL · parent_chunks、Milvus · insurance_collection | 先定位短文本，再回查完整章节 |

## 知识库维护

[命令行入口](app/rag/__main__.py) 按 PDF 文件名匹配产品。导入前可以先在 PostgreSQL 中检查：

```sql
SELECT id, clause_name FROM products ORDER BY clause_name, id;
```

唯一匹配时使用根目录指南中的命令。多款产品共用一份 PDF 时，可通过 [RAGPipeline](app/rag/pipeline.py) 的 `parse(pdf)` 解析一次，再对每个确认过的产品 ID 分别异步调用 `ingest_markdown(markdown, filename, product_id)`。不要随意选第一个 ID，否则其他产品按 ID 过滤时查不到条款。

## 回归测试

```powershell
uv run python -m unittest discover -s tests -v
```

[顾问测试](tests/test_advisor.py) 和 [接口测试](tests/test_chat_http.py) 覆盖工作流及 HTTP 行为。测试使用模拟依赖，真实模型、重排和数据库连接仍需单独验证。
