# Atlas Agent 实现记录

更新时间：2026-08-23

本文档记录当前后端已经完成的工作，作为后续新会话继续开发的上下文。用户提供的方案文档是开发规格；本项目当前实现到后端 MVP，前端和多 Agent 扩展暂未开始。

## 当前状态

- Python `3.12.10`
- FastAPI 服务可运行于 `http://127.0.0.1:8000`
- 默认支持本地 Mock Gateway，也支持 OpenAI-compatible Provider
- 当前已接入并验证 DeepSeek OpenAI-compatible 接口
- 数据库使用 SQLite，默认路径为 `data/atlas.db`
- 测试、ruff、mypy 均已通过

最近一次验证结果：`13 passed`，`ruff check` 通过，`mypy app` 通过。

## 已实现能力

### Agent Runtime

- ReAct 循环：模型决策、工具调用、工具观察、最终回答
- Plan-and-Execute：结构化计划、步骤依赖、步骤状态和结果
- 统一 `ModelGateway` 抽象
- OpenAI-compatible Provider 适配
- Mock Gateway：无模型密钥也可运行 Demo 和测试
- 临时 Provider 错误最多一次 fallback
- Pydantic 结构化决策协议：`final` 和 `tool_call`
- 模型输出兼容层：支持原生 `tool_calls`、`payload.text`、`data.content`、`response.message` 等常见包装

### 可靠性和安全

- 运行限制：迭代次数、运行时间、工具调用次数、同一动作重复次数
- 重复动作、乒乓调用、无进展观察检测
- 工具失败结构化返回，不让单个工具异常崩溃整个运行
- 可重试工具指数退避
- 工具白名单和 Pydantic 参数 Schema 校验
- URL 仅允许 HTTP/HTTPS，可限制域名，拒绝本地/私有网络地址
- 本地文件只能读取项目目录内的文本文件
- 没有任意 Shell、删除文件、发邮件等高风险工具
- 超长工具结果截断，外部网页结果标记为不可信数据

### DeepSeek thinking 模式兼容

DeepSeek thinking 模式的 assistant 响应可能同时包含 `content`、`tool_calls` 和 `reasoning_content`。

- 当前运行内：工具调用后的 `reasoning_content` 只保存在内存，用于下一次请求的协议续接
- 数据库和事件中不保存完整思维链
- 服务重启或历史恢复时：没有 continuation 的旧 assistant 消息会转成“历史助手回答”文本，避免 DeepSeek 要求不存在的 `reasoning_content`
- 原生工具调用仍会保留 `assistant -> tool` 协议链
- 普通聊天不应因历史工具调用而触发模型协议错误

相关代码：`app/agent/gateway.py`、`app/agent/context.py`、`app/agent/loop.py`。

## 目录和职责

```text
app/
├── main.py                 FastAPI app、REST、SSE 路由
├── runtime.py              运行时依赖组装、后台任务、取消和事件流
├── config.py               环境变量和硬限制配置
├── agent/
│   ├── loop.py             AgentLoop 主循环
│   ├── gateway.py          ModelGateway、Mock、OpenAI-compatible、DeepSeek 兼容
│   ├── context.py          最近 5 轮、历史摘要、上下文压缩
│   ├── planner.py          Plan-and-Execute 计划
│   ├── evaluator.py        基础评估
│   ├── loop_detector.py    重复/乒乓/无进展检测
│   ├── recovery.py         失败恢复和终止回答
│   ├── graph.py            后续接入 LangGraph 的稳定适配边界
│   ├── router.py            可选执行模式推荐
│   └── state.py             AgentState 导出
├── models/schemas.py       Pydantic API 和运行时协议
├── tools/
│   ├── registry.py         工具注册、Schema 校验、超时、重试、并发
│   └── builtin.py          calculator/current_time/web_search/fetch_url/read_local_file
├── storage/
│   ├── database.py         SQLite 初始化和连接
│   └── repository.py       sessions/messages/runs/events/checkpoints CRUD
├── safety/policy.py        调用前安全策略
└── observability/trace.py  JSONL trace 导出工具
```

## 数据表

- `sessions`：会话、`thread_id`、标题、摘要、token 估算
- `messages`：用户、assistant、tool、summary 消息
- `runs`：运行状态、执行模式、token、停止原因和错误
- `events`：结构化运行轨迹，带 `sequence`
- `checkpoints`：可序列化 `AgentState`，用于恢复，不替代业务表

## API

```text
GET    /health
POST   /api/sessions
GET    /api/sessions
GET    /api/sessions/{session_id}
DELETE /api/sessions/{session_id}
POST   /api/sessions/{session_id}/messages
GET    /api/sessions/{session_id}/messages
GET    /api/sessions/{session_id}/state
GET    /api/runs/{run_id}
POST   /api/runs/{run_id}/cancel
GET    /api/runs/{run_id}/events
GET    /api/sessions/{session_id}/trace
```

`POST /api/sessions/{session_id}/messages` 接受：

```json
{
  "message": "计算 12 * 7",
  "execution_mode": "react",
  "stream": false
}
```

`execution_mode` 支持 `react` 和 `plan_and_execute`。`stream=true` 或请求头 `Accept: text/event-stream` 时返回 SSE。

## 配置

配置模板在 `.env.example`，真实 `.env` 不应提交到版本库。DeepSeek 使用：

```text
ATLAS_DEFAULT_PROVIDER=openai-compatible
ATLAS_DEFAULT_MODEL=deepseek-v4-flash
ATLAS_OPENAI_BASE_URL=https://api.deepseek.com
ATLAS_OPENAI_API_KEY=你的密钥
ATLAS_FALLBACK_PROVIDER=mock
ATLAS_FALLBACK_MODEL=atlas-rule-based
```

如果更换模型，优先确认它是否支持 OpenAI-compatible `/chat/completions`、结构化 JSON、工具调用和 thinking 模式字段。

## 验证命令

```powershell
cd D:\AgentProject\MyAgent
.\.venv\Scripts\pytest.exe -q --basetemp .pytest-tmp
.\.venv\Scripts\ruff.exe check app tests scripts
.\.venv\Scripts\mypy.exe app
.\.venv\Scripts\python.exe scripts\demo.py
```

服务启动：

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Swagger：`http://127.0.0.1:8000/docs`

## 下一阶段建议

新会话可以从以下顺序继续：

1. 前端聊天界面：会话列表、消息流、运行状态和 SSE 事件展示
2. 前端 Plan-and-Execute 计划面板、工具调用和错误状态
3. API 客户端层和前端取消/重连/历史恢复
4. 30 个评估任务及完成率、工具成功率、延迟、token 指标
5. 真实 web search Provider（保持现有 `ToolSpec` 协议）
6. LangGraph checkpoint 适配；不要让核心 API 直接绑定具体 Provider
7. M8 多 Agent / Deep Agents，仅在当前 MVP 稳定后通过 `SubAgentRunner` 适配层引入

## 已知边界

- 当前没有前端页面
- `web_search` 目前是确定性的 Mock 实现
- token 估算使用 `len(text) // 4`
- SQLite 适合个人本地项目，不以分布式部署为目标
- 完整 reasoning chain 不会持久化；如需调试，只记录错误摘要、动作、工具参数、结果摘要和模型元数据

## 前端实现（Atlas Agent Vue 工作台）

当前前端位于 `frontend/`，使用 Vue 3、TypeScript、Vite 和 Pinia。开发服务默认运行于 `http://127.0.0.1:5173`，通过 Vite proxy 将 `/api` 和 `/health` 转发到 `http://127.0.0.1:8000`。

启动前端：

```powershell
cd D:\AgentProject\MyAgent\frontend
npm install
npm run dev
```

验证前端：

```powershell
npm run typecheck
npm run build
```

前端工作台包含会话导航、ReAct/Plan-and-Execute 模式切换、Markdown 消息、运行指标、计划步骤和结构化事件轨迹。消息接口使用 `stream=true` 并通过 Fetch `ReadableStream` 消费 SSE；事件游标记录在前端运行态中，断线后从 `GET /api/runs/{run_id}/events?after=<sequence>&stream=true` 继续订阅。

为确保对话在运行过程中可见地逐段输出，`AgentLoop._complete` 会将最终回答按约 18 个字符切片，并在 `assistant_delta` 事件之间让出约 35ms 的异步时间片，避免浏览器把所有事件合并成一次读取。`run_completed` 仍是最终提交边界，前端会在该事件后重新读取消息、运行和 checkpoint，确保乐观消息与 SQLite 持久化数据一致。
