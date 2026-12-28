# 安心保 · 保险智能顾问

**Insurance Advisor Agent** 是一个基于 React、FastAPI、LangChain 和 LangGraph 的保险咨询练习项目。用户可以多轮筛选产品、追问保障条款、展开引用核对原文，并在确认后保存方案。

[快速启动](#快速启动) · [条款检索](#条款检索) · [后端导读](agent-service/README.md) · [前端导读](frontend/README.md) · [部署指南](deploy/README.md)

## 试一次完整咨询

| 你可以这样问 | 观察什么 |
| --- | --- |
| 我想给自己买一份重疾险，有哪些在售产品？ | 顾问从产品目录查询候选项，必要时继续询问需求 |
| 复星联合医联有盟重疾险的等待期怎么规定？ | 在已导入该条款的环境中，点击回答中的引用，核对文件名、章节和原文 |
| 如果在等待期内确诊呢？ | 检查追问是否仍引用上一轮选定的产品 |
| 帮我把选好的产品保存为方案。 | 检查确认卡上的产品信息，确认后再保存 |

## 系统如何工作

```mermaid
flowchart TD
    UI["React 咨询界面"] -->|"问题 / 确认结果"| API["FastAPI"]
    API --> G["LangGraph 意图路由"]
    G --> A["保险顾问与工具"]
    G --> C["日常对话"]
    A -->|"产品查询 / 方案保存"| PG[("PostgreSQL")]
    A --> R["按产品检索条款"]
    R -->|"混合召回与重排"| M[("Milvus")]
    R -->|"按父块 ID 取原文"| PG
    API -->|"SSE 流式回复与引用"| UI
```

| 目录 | 主要职责 | 建议先看 |
| --- | --- | --- |
| [agent-service](agent-service/) | 对话编排、业务接口、知识库导入与检索 | [主图](agent-service/app/agents/orchestrator.py) · [导入流程](agent-service/app/rag/pipeline.py) |
| [frontend](frontend/) | 产品浏览、会话管理、引用抽屉和确认卡 | [咨询页](frontend/src/AdvisorPage.tsx) |
| [deploy](deploy/) | 数据库、向量检索服务、管理界面和初始化 SQL | [Docker Compose](deploy/docker-compose.yml) |

## 快速启动

以下命令使用 PowerShell，两个终端均从仓库根目录开始。建议使用 Python 3.12、uv、Node.js 20 和 npm。

**已有可用的虚拟机环境**，直接连接现有 PostgreSQL 和 Milvus，保留本地配置。**首次搭建**，先按照 [部署指南](deploy/README.md) 配置密码和百炼密钥，在 deploy 下运行 `docker compose up -d`。初始化 SQL 在首次创建空数据库时执行。

### 1. 准备条款检索模型

在运行后端的机器上启动 Ollama，首次使用时下载模型。查询条款时保持 Ollama 运行。

```powershell
ollama pull qwen3-embedding:0.6b
```

### 2. 启动后端

```powershell
cd agent-service
uv sync
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

按 [配置模板](agent-service/.env.example) 填写本地 `.env`，再运行 `uv run python -m app.main`。

| 配置项 | 填写说明 |
| --- | --- |
| DB_HOST、DB_PORT、DB_NAME、DB_USER、DB_PASSWORD | 对应 PostgreSQL 的连接参数，数据库密码与部署配置保持一致 |
| MILVUS_HOST、MILVUS_PORT | Milvus 主机和端口，默认端口 19530。使用虚拟机时检查两个数据库的主机地址 |
| DEEPSEEK_API_KEY、CHAT_MODEL | 配置对话模型密钥和账号可用的模型名 |
| MINERU_TOKEN | 云端解析 PDF 时使用，日常查询已入库条款无需再次解析 |

### 3. 启动前端

在第二个终端执行，依赖已安装时可跳过 `npm ci`。

```powershell
cd frontend
npm ci
npm run dev
```

打开 [安心保首页](http://localhost:5173/)，完成演示登录后进入智能咨询。

## 条款检索

产品目录和条款知识库分别维护。能列出产品，只说明产品查询可用。要核对保障细节，还需要导入对应条款。

**导入阶段**　PDF、向量库数据与本地凭据不随仓库发布。配置 MINERU_TOKEN 并确认文档可上传至 MinerU 云服务后，在 agent-service 下执行以下命令，将示例路径换成真实文件路径。

```powershell
uv run python -m app.rag "D:\kb\复星联合医联有盟重疾险条款.pdf"
```

此命令要求文件名唯一匹配产品目录。共用同一文件的产品需分别指定产品 ID 调用 [RAGPipeline](agent-service/README.md#知识库维护)。MinerU 输出 Markdown 后，按标题划分章节，保存至 PostgreSQL。章节再切成最多 650 字符、目标重叠 100 字符的子块，写入 Milvus。

**查询阶段**　以“等待期内确诊”为例，语义检索可以找到措辞不同的相关段落，BM25 可以命中“等待期”等原词。当前 [检索实现](agent-service/app/rag/clause_search.py) 按以下顺序处理：

1. 限定产品 ID，按稠密向量 0.4、BM25 0.6 加权融合，最多召回 12 个子块。
2. Milvus 调用百炼 `gte-rerank-v2` 对问题与候选文本重排，最多保留 8 个子块。
3. 按父块 ID 去重，从 PostgreSQL 回查最多 3 个章节。这样回答可以引用同一章节中的上下文和例外条件。

## 验证与排查

| 现象 | 优先检查 |
| --- | --- |
| 访问 8001 根路径得到 404 | 打开 [健康检查](http://127.0.0.1:8001/health) 或 [接口文档](http://127.0.0.1:8001/docs)，页面入口在 5173 |
| 启动时报 10048 | 用 `Get-NetTCPConnection -LocalPort 8001 -State Listen` 检查已有进程，避免重复启动 |
| 页面没有产品 | 对比 [后端产品接口](http://127.0.0.1:8001/api/v1/products) 和 [前端代理接口](http://localhost:5173/api/v1/products) 的返回 |
| 能推荐产品却查不到条款 | 检查对应产品 ID 的父块和子块、Ollama 模型、Milvus 连接及百炼重排配置 |

在 agent-service 下执行 `uv run python -m unittest discover -s tests -v`。在 frontend 下执行 `npm run build`。

## 使用边界

当前用户身份使用演示请求头，理赔与人工转接为占位流程，请勿直接用于生产环境。对话、文档解析和重排会调用外部服务。演示时请使用获授权的资料，避免输入真实身份、健康或保单信息。生成的回答仅供学习，核对条款时请以正式合同为准。
