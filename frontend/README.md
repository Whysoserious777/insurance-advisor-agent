# 安心保 · 保险咨询前端

React、TypeScript 和 Ant Design 构建产品列表、智能咨询和方案确认界面。[返回项目启动指南](../README.md)

## 本地运行

先启动后端，再在本目录执行。首次安装或锁文件更新时运行第一行。

```powershell
npm ci
npm run dev
```

打开 [首页](http://localhost:5173/)，完成演示登录后进入 [智能咨询](http://localhost:5173/advisor)。执行 `npm run build` 可进行类型检查并生成静态资源。

## 从页面定位代码

| 想了解的功能 | 入口 |
| --- | --- |
| 页面导航和登录状态 | [App.tsx](src/App.tsx) |
| 会话切换、流式回复和方案确认卡 | [AdvisorPage.tsx](src/AdvisorPage.tsx) |
| API 请求与流式事件处理 | [api.ts](src/api.ts) |
| 消息排版和条款引用中的表格 | [MarkdownMessage.tsx](src/MarkdownMessage.tsx) · [ClauseContent.tsx](src/ClauseContent.tsx) |

## 后端地址配置

本地开发默认代理到 `http://127.0.0.1:8001`。如需覆盖，复制 `.env.example` 为 `.env.local` 后修改 `VITE_BACKEND_HOST` 和 `VITE_BACKEND_PORT`。重启 Vite 后访问 [产品接口](http://localhost:5173/api/v1/products) 检查代理。请勿将模型密钥写入前端环境变量。

容器运行时通过 `BACKEND_HOST` 和 `BACKEND_PORT` 配置 Nginx 代理目标，默认值为 `backend:8001`。使用 [Dockerfile](Dockerfile) 单独构建时，应指定容器可访问的后端地址。[Nginx 配置](nginx.conf) 已关闭 API 代理缓冲，以便逐步显示回复。
