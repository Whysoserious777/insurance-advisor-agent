# 安心保 · 基础服务部署

[返回项目首页](../README.md) · 本目录只启动数据库及检索基础服务。前端、Agent 服务和 Ollama 分别启动。

## 五个容器各做什么

| 服务 | 默认宿主机端口 | 在项目中的作用 |
| --- | --- | --- |
| PostgreSQL | 5432 | 保存产品、会话、工作流检查点、保险方案和条款父块 |
| Milvus | 19530 / 9091 | 通过 19530 提供子块检索，9091 提供健康检查 |
| etcd | 仅容器网络 | 保存 Milvus 管理集合等资源所需的元数据 |
| MinIO | 9000 / 9001 | 为 Milvus 存放数据和索引文件，9001 是管理控制台 |
| Attu | 3000 | 在浏览器里查看 Milvus 集合、字段和数据 |

查看条款时可打开 [Attu](http://localhost:3000)，找到 `insurance_collection`。查看产品时用数据库客户端连接 PostgreSQL 的 5432 端口。若容器运行在虚拟机上，请将 localhost 换为虚拟机地址。

## 首次部署

在本目录执行以下 PowerShell 命令。已有本地配置时会跳过复制。

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
if (!(Test-Path milvus/user.yaml)) { Copy-Item milvus/user.yaml.example milvus/user.yaml }
```

1. 在 `.env` 设置 `POSTGRES_PASSWORD` 和 `MINIO_ROOT_PASSWORD`。后端的 `DB_PASSWORD` 必须匹配 PostgreSQL 的密码。
2. 在 `milvus/user.yaml` 的 `credential.dashscope_apikey.apikey` 填写百炼密钥。Milvus 使用它调用重排模型。
3. 启动前检查配置，随后查看容器状态。

```powershell
docker compose config --quiet
docker compose up -d
docker compose ps
```

## 初始化与排查

首次创建空数据库时，PostgreSQL 依次执行 [业务表和产品数据](postgres/init/01-init-biz-schema.sql) 与 [会话和条款父块表](postgres/init/02-init-agent-schema.sql)。已有数据卷时，重启不会自动重跑脚本或修改数据库密码。初始化脚本不包含 PDF 解析结果。

如果 Attu 无法连接，先检查 etcd 和 MinIO 是否健康，再检查 Milvus 日志。

```powershell
docker compose logs --tail 60 etcd minio milvus
```

日常暂停用 `docker compose stop`，恢复用 `docker compose start`。请在可信网络内运行，限制管理端口访问，并将真实密钥保留在本地。
