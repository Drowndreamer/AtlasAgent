# Atlas Agent

Atlas Agent 是一个本地运行、可恢复的 Python Agent Runtime 后端，用来展示 ReAct、Plan-and-Execute、工具安全边界、SQLite 持久化、上下文压缩和结构化运行轨迹。当前阶段只实现后端，不包含前端页面，也不引入向量数据库、Shell 执行、邮件发送或多 Agent 网络。

## 能力概览

- `react`：直接进入受限 ReAct 循环，适合问答和短任务。
- `plan_and_execute`：先生成结构化步骤，再执行工具并记录步骤状态。
- 默认 `mock` Model Gateway：不需要密钥即可演示；可配置 OpenAI-compatible Provider，临时错误只会触发一次 fallback。
- `calculator`、`current_time`、`web_search`（Mock）、`fetch_url`、`read_local_file` 五个工具。
- 所有工具调用经过白名单、Pydantic Schema、超时、返回长度和路径/URL 策略。
- SQLite 保存 `sessions`、`messages`、`runs`、`events` 和可恢复 checkpoint。
- 最近 5 轮完整保留；上下文估算超过 80% 时生成历史摘要。
- 运行时限制：默认 12 轮、120 秒、30 次工具调用、同一动作连续 3 次。
- SSE 事件包括 `run_started`、`model_*`、`tool_*`、`context_compacted`、`reflection_created`、`loop_detected` 和 `run_completed`。

核心实现位于 `app/agent/loop.py`，`app/agent/graph.py` 提供稳定的图适配边界，API 层只负责请求校验、任务启动和查询，循环逻辑不会散落在 API 处理函数中。

## 启动

```powershell
cd D:\AgentProject\MyAgent
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

健康检查：`GET http://127.0.0.1:8000/health`

默认使用本地规则网关，不配置模型密钥也能运行完整演示。切换到 OpenAI-compatible Provider：

```text
ATLAS_DEFAULT_PROVIDER=openai-compatible
ATLAS_DEFAULT_MODEL=your-model
ATLAS_OPENAI_BASE_URL=https://api.openai.com/v1
ATLAS_OPENAI_API_KEY=...
```

配置不完整时服务启动会明确报错，而不是静默运行到模型调用阶段才失败。

## API 示例

创建会话：

```powershell
$session = Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/sessions `
  -ContentType application/json -Body '{"title":"演示"}'

$body = '{"message":"计算 2 + 3 * 4","execution_mode":"react"}'
$accepted = Invoke-RestMethod -Method Post `
  "http://127.0.0.1:8000/api/sessions/$($session.id)/messages" `
  -ContentType application/json -Body $body

Invoke-RestMethod "http://127.0.0.1:8000/api/runs/$($accepted.run_id)"
Invoke-RestMethod "http://127.0.0.1:8000/api/runs/$($accepted.run_id)/events"
```

规划模式：

```json
{
  "message": "比较 SQLite 和 Postgres 并给出建议",
  "execution_mode": "plan_and_execute"
}
```

聊天请求设置 `"stream": true`，或发送 `Accept: text/event-stream`，会直接返回 SSE。也可以使用 `GET /api/runs/{run_id}/events?stream=true` 订阅已有运行。`GET /api/sessions/{session_id}/trace` 返回该会话的完整结构化轨迹。

完整接口：

```text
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

## 测试与 Demo

```powershell
.\.venv\Scripts\pytest.exe -q --basetemp .pytest-tmp
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\python.exe scripts/demo.py
```

`scripts/demo.py` 使用 ASGI 客户端跑一遍 ReAct 和 Plan-and-Execute，不需要网络或外部 API Key。

## 持久化和恢复

应用数据库默认是 `data/atlas.db`。`sessions.thread_id` 与会话一一对应；checkpoint 保存可序列化 `AgentState`，业务消息和事件单独保存，二者不互相替代。服务重启后，同一 `session_id` 仍能查询历史、状态和 trace；如果运行在硬限制前中断，下一次消息会从未完成 checkpoint 继续使用已有计划和工具历史。

## 实施边界

方案文档中的 Deep Agents、多 Agent、MCP、向量记忆和高风险副作用工具属于后续扩展，没有被当前实现偷偷引入。当前网关和工具均通过内部协议隔离，后续可在不改变 `AgentState` 和 API 契约的情况下接入真实 Provider 或搜索服务。
