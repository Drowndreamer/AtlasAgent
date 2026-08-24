# Atlas Agent：个人项目开发规格（后端优先）

> 本文档是交给 Codex 的开发任务书。用户提供的其他方案仅作为参考资料；以下内容是本项目的最终约束和取舍。

## 1. 项目目标

构建一个本地运行的研究与任务执行 Agent，作为个人简历项目展示 Agent Runtime 的完整工程能力。

用户输入问题后，系统应能够：

- 判断任务是简单问答还是多步骤任务
- 通过 ReAct 循环进行推理、工具调用和观察
- 对复杂任务先规划再执行
- 在工具失败时重试，并在必要时进行 Reflexion
- 持久化会话、消息和运行事件
- 重启服务后从 SQLite 恢复之前中断的会话
- 上下文使用量超过 80% 时自动压缩
- 检测重复调用、乒乓调用和无进展循环
- 通过后端 API 查询会话、消息和执行轨迹；前端暂不属于当前实现阶段

项目定位为个人项目，不追求企业级分布式部署。优先保证架构清晰、功能可运行、行为可解释、测试可验证。

## 2. 明确边界

### 必须实现

- Python Agent Runtime
- ReAct Agent Loop
- Plan-and-Execute 模式
- 失败重试与基础 Reflexion
- 工具注册系统和严格参数 Schema
- SQLite 会话持久化
- 短期上下文管理
- 最近 5 轮完整保留
- 旧消息摘要压缩
- 80% Token 阈值触发压缩
- 运行超时、循环次数和工具调用次数限制
- 重复动作检测
- 后端 SSE 流式事件接口
- 会话历史和会话恢复 API
- 结构化运行日志
- 基础评估数据集和测试

### 暂不实现

- 向量数据库和长期语义记忆
- Pinecone、Milvus、Mem0 等外部记忆服务
- 任意 Shell 执行
- 文件删除、邮件发送等高风险副作用工具
- 分布式消息队列
- 企业级多租户权限系统
- 复杂的十多个 Agent 协作网络

## 3. 推荐技术栈

- Python 3.11+
- FastAPI
- Pydantic
- SQLAlchemy 2
- aiosqlite
- httpx
- tenacity
- LangGraph StateGraph
- LangChain 消息、工具和模型抽象
- pytest + pytest-asyncio
- ruff + mypy
- uv 或 Poetry

LangGraph 负责状态图、节点编排和 checkpoint；LangChain 负责消息、模型和工具协议。模型层使用 OpenAI-compatible 接口，并设计统一 ModelGateway 抽象。后续可选接入 Ollama，但 Agent Runtime 不得直接依赖具体模型厂商 SDK。

依赖版本必须在项目初始化时锁定，并以当前官方文档验证具体 API。不要根据记忆猜测 LangGraph、LangChain 或 Deep Agents 的接口。

## 4. 总体架构

~~~text
FastAPI API
  │ HTTP + SSE
  ▼
Agent Runtime（LangGraph StateGraph）
  ├── Task Router
  ├── ReAct Graph
  ├── Optional Plan-and-Execute Graph
  ├── Tool Registry / Executor
  ├── Context Manager
  ├── Retry / Recovery
  ├── Loop Detector
  ├── Evaluator / Reflexion
  └── Safety Policy
  ▼
Model Gateway（LangChain ChatModel 适配）
  ▼
SQLite 应用表 + LangGraph Checkpoint
~~~

核心公式：

~~~text
Agent = Model Gateway + LangGraph Graph + Tools + Context Manager + Persistence
~~~

前端不属于当前实现阶段。后端必须先提供稳定的 REST、SSE 和查询接口，未来可以接入任意前端。

## 5. Agent 行为模型

### 5.0 用户可选执行模式

每次运行都必须支持 `execution_mode` 参数，取值为：

- `react`：默认模式，直接进入 ReAct 图，适合简单问答、单工具或短任务。
- `plan_and_execute`：用户主动选择的规划模式，先生成计划，再逐步执行和评估，适合研究、比较、写作和多步骤任务。
- `auto`：可选便捷模式，由轻量 Router 根据问题复杂度推荐模式；第一版可以只实现前两种模式。

示例请求：

~~~json
{
  "session_id": "session-123",
  "message": "比较三个数据库并给出选型建议",
  "execution_mode": "plan_and_execute"
}
~~~

模式选择必须记录到 `runs.execution_mode` 和运行事件中。用户在 Plan 模式下应能看到计划、步骤状态、失败步骤和重新规划结果。用户选择 ReAct 时，不应强制先生成计划。

### 5.0.1 LangGraph 图设计

至少实现以下节点和路由：

~~~text
START
  → load_context
  → react_agent 或 planner（由 execution_mode 决定）
  → tools
  → evaluate / reflect（按条件）
  → should_continue
  → END
~~~

`AgentState` 至少包含：`messages`、`execution_mode`、`plan`、`current_step`、`tool_history`、`reflection`、`iteration`、`token_usage`、`done`、`stop_reason`。

使用 LangGraph checkpoint 保存图状态，`thread_id` 与应用层 `sessions.thread_id` 一一对应。运行中断后，后端可使用同一个 `thread_id` 继续执行；应用表保存业务消息和 trace，checkpoint 保存图运行态，二者不能互相替代。

### 5.1 简单任务：ReAct

~~~text
用户问题
  → 模型决策
  → 工具调用
  → 工具观察
  → 模型继续决策
  → 最终回答
~~~

### 5.2 复杂任务：Plan-and-Execute

~~~text
用户问题
  → Planner 生成结构化步骤
  → Executor 执行当前步骤
  → Evaluator 验证结果
  → 继续执行、重新规划或结束
~~~

计划步骤至少包含：id、description、status、dependencies、result。

### 5.3 失败场景：Reflexion

Reflexion 只在工具失败、评估不通过、连续无进展或即将达到硬限制时触发。反思结果必须结构化保存：

~~~json
{
  "failure": "失败描述",
  "cause": "可能原因",
  "lesson": "下次应遵循的经验",
  "next_action": "下一步动作"
}
~~~

不要保存或展示完整 Chain of Thought，只保存简短的行动摘要、工具输入输出和结构化反思。

## 6. Agent Loop 要求

实现一个可测试的 AgentLoop，不得把循环逻辑散落在 API 层。

~~~python
async def run_agent(session_id: str, user_input: str):
    run = await run_repo.create_run(session_id)
    await message_repo.add_user_message(session_id, user_input)

    for iteration in range(MAX_ITERATIONS):
        context = await context_manager.build_context(session_id)

        if context.token_usage > context.limit * 0.8:
            await context_manager.compact(session_id)
            context = await context_manager.build_context(session_id)

        decision = await model_gateway.complete(context)
        decision = validate_decision(decision)

        if decision.type == "final":
            await message_repo.add_assistant_message(session_id, decision.answer)
            return decision.answer

        await safety_policy.check(decision.tool_calls)
        observations = await tool_executor.execute_batch(decision.tool_calls)
        await message_repo.add_tool_observations(session_id, observations)

        if loop_detector.is_stuck():
            return await recovery_manager.handle_loop(run)

    return await recovery_manager.handle_iteration_limit(run)
~~~

默认硬限制：

~~~text
MAX_ITERATIONS = 12
MAX_RUNTIME_SECONDS = 120
MAX_TOOL_CALLS = 30
MAX_SAME_ACTION = 3
~~~

Agent 必须支持自然终止和硬限制终止，并在终止时返回已完成内容、未完成内容和终止原因。

## 7. 模型输出协议

模型只能输出结构化 JSON，使用 Pydantic 校验。

工具调用：

~~~json
{
  "type": "tool_call",
  "summary": "需要搜索资料",
  "tool_calls": [
    {
      "name": "web_search",
      "arguments": {"query": "SQLite WAL mode concurrency"}
    }
  ]
}
~~~

最终回答：

~~~json
{
  "type": "final",
  "summary": "任务已完成",
  "answer": "最终回答内容",
  "sources": []
}
~~~

非法 JSON、未知工具和不符合 Schema 的参数都必须进入错误恢复流程，而不是直接崩溃。

### 7.1 模型网关

模型调用必须通过统一网关，Agent Graph 不得直接创建具体厂商客户端。

### 统一能力

- `complete(messages, tools, model=None)`：非流式结构化输出
- `stream(messages, tools, model=None)`：流式输出片段和运行元信息
- `summarize(messages)`：上下文摘要
- `evaluate(task, state)`：任务完成度评估
- `reflect(failure, state)`：失败反思

### Provider 适配

第一版至少支持一个 OpenAI-compatible Provider，并预留配置化 Provider 适配接口。可选配置 DeepSeek、OpenAI、Qwen 或 Ollama；不要求第一阶段同时接入全部 Provider。

网关配置至少包括：

~~~text
default_provider
default_model
fallback_provider
fallback_model
request_timeout
max_retries
temperature
~~

当主 Provider 遇到可判定的临时错误时，网关最多执行一次降级切换，然后把实际使用的 provider、model、延迟、输入输出 Token 和错误信息写入 trace。参数错误和模型输出校验错误不能通过无限切换模型掩盖。

模型网关应返回统一的 `ModelResponse`，至少包含：`content`、`tool_calls`、`provider`、`model`、`prompt_tokens`、`completion_tokens`、`latency_ms`、`finish_reason`。

## 8. 工具系统

工具通过注册表管理，Agent Loop 只依赖统一接口。

~~~python
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    risk_level: str
    timeout_seconds: int
    retryable: bool
    idempotent: bool

    async def execute(self, arguments: dict) -> ToolResult: ...
~~~

第一版工具：

1. calculator：执行受限数学表达式
2. current_time：返回时区时间
3. web_search：接入 Tavily 或先提供 Mock 实现
4. fetch_url：读取网页正文并限制最大返回长度
5. read_local_file：只允许读取项目目录内的文本文件

工具返回统一格式：

~~~json
{
  "success": true,
  "content": "受控长度的内容",
  "summary": "结果摘要",
  "truncated": false,
  "retryable": false,
  "metadata": {}
}
~~~

只读工具之间没有依赖时允许 asyncio.gather 并发执行。结果必须按原始调用顺序写回上下文。

## 9. 短期记忆与 SQLite

“短期记忆”在本项目中表示：当前会话的持久化对话历史、历史摘要和未完成运行状态。不会实现跨会话的语义检索记忆。

### sessions

~~~sql
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    summary TEXT,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    token_estimate INTEGER DEFAULT 0
);
~~~

### messages

~~~sql
CREATE TABLE messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    turn_index INTEGER NOT NULL,
    tool_name TEXT,
    tool_call_id TEXT,
    token_estimate INTEGER DEFAULT 0,
    is_summary INTEGER NOT NULL DEFAULT 0,
    metadata TEXT,
    created_at DATETIME NOT NULL,
    FOREIGN KEY(session_id) REFERENCES sessions(id)
);
~~~

### runs

~~~sql
CREATE TABLE runs (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    status TEXT NOT NULL,
    execution_mode TEXT NOT NULL DEFAULT 'react',
    iteration_count INTEGER DEFAULT 0,
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    stop_reason TEXT,
    error_message TEXT,
    started_at DATETIME NOT NULL,
    finished_at DATETIME,
    FOREIGN KEY(session_id) REFERENCES sessions(id)
);
~~~

### events

~~~sql
CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at DATETIME NOT NULL,
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
~~~

事件类型至少包括：run_started、model_started、model_completed、tool_started、tool_completed、tool_failed、context_compacted、reflection_created、loop_detected、run_completed。

## 10. 上下文管理

上下文构建顺序：

~~~text
系统提示词
→ 任务约束
→ 历史摘要
→ 最近 5 轮完整对话
→ 当前计划和未完成步骤
→ 最近工具观察
→ 当前用户消息
~~~

规则：

- 最近 5 轮完整保留
- 更早消息生成结构化摘要
- 上下文估算使用量超过模型限制的 80% 时触发压缩
- 工具结果独立截断或摘要，不直接塞入全部原文
- 当前用户消息、系统规则和未完成计划不可被压缩丢失
- 摘要不超过约 800 Token

摘要必须保留：用户要求、已确认事实、已完成步骤、未完成步骤、关键约束、失败方案和待解决问题。

Token 估算第一版可使用 len(text) // 4，后续再替换为模型对应 tokenizer。

## 11. 错误恢复与死循环检测

重试策略：网络超时、429、临时 5xx 可指数退避重试；参数错误、权限错误、文件不存在等不可重试。

Action Hash 使用工具名和规范化参数生成，用于识别：

- 相同工具和参数连续重复
- 工具 A / 工具 B 乒乓切换
- 多轮输出几乎相同但没有新观察
- 任务已经完成却继续调用工具

检测到异常后依次尝试：

1. 注入停止重复的恢复提示
2. 触发一次 Reflection
3. 基于已有结果生成最终答案
4. 超过限制时终止并保留进度

## 12. 安全策略

### 调用前

- 工具白名单
- Pydantic 参数校验
- URL 域名和文件路径限制
- 高风险工具默认拒绝

### 执行时

- 每个工具独立超时
- 返回大小限制
- 并发数量限制
- 禁止任意 Shell 执行

### 返回后

- 截断超长内容
- 清理疑似 API Key 和密码
- 将外部网页内容标记为不可信数据
- 防止网页文本覆盖系统规则

### 12.1 可观测性和 Trace

每次运行都生成 `run_id` 和 `trace_id`。应用事件写入 SQLite `events` 表；另外允许以 JSONL 格式导出，便于调试和简历演示。

每轮至少记录：

~~~json
{
  "run_id": "run-123",
  "step": 3,
  "node": "react_agent",
  "execution_mode": "react",
  "action_summary": "搜索 SQLite WAL 文档",
  "tool_name": "web_search",
  "observation_summary": "返回 5 条结果",
  "provider": "openai-compatible",
  "model": "model-name",
  "prompt_tokens": 1200,
  "completion_tokens": 180,
  "context_usage": 0.62,
  "latency_ms": 2400,
  "status": "success"
}
~~~

不要将完整思维链作为 trace 持久化。保存行动摘要、工具参数、工具结果摘要、模型元信息、上下文占用、异常和终止原因即可。

## 13. 后端 API（前端后置）

API：

~~~text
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
~~~

发送消息接口必须接受 `execution_mode`：`react` 或 `plan_and_execute`。后端应拒绝未知模式，并将实际模式写入运行记录。

聊天接口使用 SSE，至少发送：

~~~text
run_started
assistant_delta
tool_started
tool_completed
context_compacted
reflection_created
run_completed
~~~

本阶段只实现后端接口，不实现页面布局。SSE 事件协议要足够稳定，使未来前端能够展示：

- 消息流和最终回答
- 当前计划、工具调用、重试、Token 和耗时
- 上下文压缩、反思、终止原因
- 运行中取消和中断恢复

## 14. 推荐目录结构

~~~text
atlas-agent/
├── pyproject.toml
├── README.md
├── .env.example
├── migrations/
├── app/
│   ├── main.py
│   ├── config.py
│   ├── api/
│   ├── agent/
│   │   ├── state.py
│   │   ├── graph.py
│   │   ├── nodes.py
│   │   ├── router.py
│   │   ├── planner.py
│   │   ├── evaluator.py
│   │   ├── reflection.py
│   │   ├── context.py
│   │   ├── termination.py
│   │   └── recovery.py
│   ├── models/
│   ├── tools/
│   ├── storage/
│   ├── safety/
│   ├── observability/
│   └── checkpoints/
├── tests/
└── scripts/
~~~

后端运行态由两部分组成：应用层 SQLite 表（会话、消息、运行、事件）和 LangGraph SQLite checkpoint。checkpoint 只负责图状态恢复，不代替业务表和可查询 trace。

## 15. 后端优先实施顺序

### M0：后端骨架和配置

- 初始化项目和配置
- 锁定 LangGraph、LangChain、FastAPI 和 SQLite 依赖版本
- 建立应用层 SQLite 表和 checkpoint 数据库
- 实现健康检查和配置校验

验收：服务可启动，模型配置缺失时给出明确错误，数据库可初始化。

### M1：LangGraph ReAct 后端

- Model Gateway 和 LangChain ChatModel 适配
- LangGraph StateGraph 最小 ReAct 图
- Tool Registry
- calculator、current_time、Mock web_search
- 结构化决策和最终回答
- `execution_mode=react`

验收：模型能够完成“决策 → 工具 → 观察 → 回答”。

### M2：工具、错误和安全边界

- 5 个基础工具
- Pydantic Schema 校验
- 结构化工具错误
- 工具超时和可重试分类
- 路径、URL、返回大小和并发限制

验收：工具失败不会使图崩溃，Agent 能根据错误修正参数或结束。

### M3：会话持久化和 checkpoint 恢复

- sessions、messages、runs、events CRUD
- LangGraph SQLite checkpoint
- `thread_id` 与 session 绑定
- 中断运行和同一会话继续执行
- 后端查询会话、消息、状态和 trace 的 API

验收：服务重启后，使用同一 session_id 可以恢复历史和图运行态。

### M4：上下文管理

- Token 估算
- 最近 5 轮保留
- 历史摘要
- 80% 阈值压缩
- 工具结果压缩

验收：长对话触发压缩，摘要保留关键约束，压缩后的上下文低于限制。

### M5：可靠性、终止和观测

- 重试、超时、取消
- 循环检测
- 事件日志
- SSE 后端事件流
- Token、耗时、模型和上下文占用 trace

验收：可查询和导出一次运行的完整事件，异常运行能说明停止原因。

### M6：用户可选 Plan-and-Execute

- Planner 节点和结构化计划
- `execution_mode=plan_and_execute`
- 步骤依赖、步骤状态和 Evaluator
- 失败后从当前步骤反思并重新规划
- 用户明确选择 ReAct 时跳过 Planner

验收：同一个请求在两种模式下行为不同；Plan 模式可恢复到未完成步骤。

### M7：评估、文档和后端打磨

- 30 个固定测试任务
- 任务完成率、工具成功率、迭代次数、延迟和 Token 指标
- README 架构图
- 后端 Demo 脚本和 API 使用说明

### 可选阶段 M8：多 Agent / 子 Agent 扩展

多 Agent 不属于核心 MVP。只有 M0-M7 稳定后才评估引入 Deep Agents。

## 16. Deep Agents 扩展策略

后续的多 Agent、子 Agent（主从 Agent）可以考虑采用 LangChain 生态的 Deep Agents 框架，但必须通过适配层接入，不得让核心业务直接绑定 Deep Agents。

### 适合使用 Deep Agents 的场景

- 主 Agent 将研究、批量分析等子任务委托给专门子 Agent
- 子 Agent 需要独立上下文、独立工具集合和独立任务目标
- 任务需要主从委托、并行扇出或角色分工

### 不应使用 Deep Agents 的场景

- 普通问答和单工具调用
- 当前 ReAct 或 Plan-and-Execute 图已经清晰解决的问题
- 只是为了增加项目名词而引入额外框架

### 扩展边界

~~~text
Coordinator（主 Agent）
  ├── Researcher（搜索和资料整理）
  └── Critic（事实、完整性和引用检查）
~~~

主 Agent 负责任务分解、委托、结果合并和最终终止；子 Agent 只返回结构化结果和摘要，不共享完整思维链。子 Agent 的工具权限必须是主 Agent 权限的子集。

实现时先定义内部 `SubAgentRunner` 协议：输入任务、上下文摘要、工具白名单，输出结构化结果、状态和 trace。Deep Agents 只作为该协议的一个实现。若当前版本 API 或依赖不稳定，使用 LangGraph 子图实现等价能力，不阻塞主项目。

MCP 也作为后续适配项处理：将 MCP 工具转换为内部 ToolSpec，不能侵入 AgentState、核心图和业务 API。

## 17. 测试与验收标准

至少覆盖：

- 单轮 ReAct
- 多轮工具调用
- 工具参数错误
- 网络错误重试
- 工具超时
- 重复调用检测
- 达到循环上限
- 上下文超过 80% 自动压缩
- 长对话摘要仍保留关键约束
- 服务重启后恢复会话
- SSE 事件顺序正确
- 用户取消运行

评估数据集建议 30 个任务：直接问答、计算、搜索、多步骤任务、工具失败和上下文恢复各 5 个。

记录：

~~~text
任务完成率
工具调用成功率
平均循环次数
平均响应时间
Token 使用量
重试次数
异常终止率
重复动作检测率
~~~

## 18. 后端演示流程

1. 通过 API 创建会话
2. 使用 `execution_mode=react` 完成一个工具调用任务
3. 使用 `execution_mode=plan_and_execute` 完成一个多步骤任务
4. 展示 Planner 生成的结构化计划
5. 模拟一次工具失败，展示重试和 Reflection 事件
6. 构造长对话，展示上下文压缩事件
7. 中断运行，重启服务后使用同一 `session_id` 继续
8. 查询并导出完整运行轨迹和指标

## 19. Codex 执行要求

Codex 开始开发时应遵循：

1. 先生成后端项目骨架、README.md 和依赖锁定文件
2. 先使用 LangGraph 实现可运行的最小 ReAct 图，再增加高级能力
3. 每个阶段完成后运行对应测试
4. Agent Loop、工具系统、上下文管理和持久化必须保持模块边界
5. 不引入未被需求要求的外部基础设施
6. 不保存完整思维链，只保存行动摘要、工具结果和反思结构
7. 所有硬限制都必须可配置并在运行事件中记录
8. 前端暂不实现；先提供完整 REST、SSE、状态恢复和 trace API
9. Deep Agents 只能作为 M8 扩展，必须经过内部 SubAgentRunner 适配层
10. 最终提供启动命令、环境变量说明、测试命令和后端 Demo 流程

## 20. 简历描述参考

> 使用 Python、FastAPI 和 SQLite 构建可恢复的 ReAct Agent Runtime，设计模型网关、工具注册系统、Plan-and-Execute、失败反思、重试和循环检测机制。

> 实现基于 Token 阈值的分层上下文管理：最近 5 轮完整保留，旧消息结构化摘要化，并对超长工具结果进行独立压缩。

> 构建 SSE 流式运行轨迹和 30 个任务的评估集，统计任务完成率、工具成功率、平均循环次数、延迟和 Token 消耗。
