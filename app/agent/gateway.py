"""Provider-neutral model gateway with a deterministic local fallback."""

from __future__ import annotations

import json
import re
import time
from abc import ABC, abstractmethod
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import Settings
from app.models.schemas import (
    Decision,
    FinalDecision,
    ModelResponse,
    Reflection,
    ToolCall,
    ToolDecision,
)


class GatewayError(Exception):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class DecisionValidationError(ValueError):
    pass


class ModelGateway(ABC):
    provider: str
    model: str

    @abstractmethod
    async def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], model: str | None = None
    ) -> ModelResponse:
        raise NotImplementedError

    async def stream(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], model: str | None = None
    ):
        response = await self.complete(messages, tools, model)
        yield response.content

    async def summarize(self, messages: list[dict[str, Any]]) -> str:
        lines = []
        for item in messages:
            content = str(item.get("content", "")).replace("\n", " ").strip()
            if content:
                lines.append(f"{item.get('role', 'unknown')}: {content[:500]}")
        return "历史摘要：" + "；".join(lines)[0:3200]

    async def evaluate(self, task: str, state: dict[str, Any]) -> dict[str, Any]:
        return {"passed": bool(state.get("last_answer")), "reason": "已有最终回答"}

    async def reflect(self, failure: str, state: dict[str, Any]) -> Reflection:
        return Reflection(
            failure=failure[:500],
            cause="模型或工具未能按预期推进任务",
            lesson="检查工具参数并避免重复执行相同动作",
            next_action="根据已有观察生成简洁回答，或调整下一次工具调用",
        )


def parse_decision(content: str) -> Decision:
    raw = content.strip()
    # Some reasoning-capable providers place hidden reasoning or prose around the JSON.
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    if not raw.startswith("{"):
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            raw = raw[start : end + 1]
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise DecisionValidationError(f"模型输出不是合法 JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise DecisionValidationError("模型输出必须是 JSON 对象")
    data = normalize_decision_object(data)
    try:
        if data.get("type") == "final":
            return FinalDecision.model_validate(data)
        if data.get("type") == "tool_call":
            return ToolDecision.model_validate(data)
        keys = ", ".join(str(key) for key in data.keys())
        raise DecisionValidationError(
            f"模型输出 type 必须是 final 或 tool_call，收到 {data.get('type')!r}，字段: {keys}"
        )
    except Exception as exc:
        if isinstance(exc, DecisionValidationError):
            raise
        raise DecisionValidationError(str(exc)) from exc


def normalize_decision_object(data: dict[str, Any]) -> dict[str, Any]:
    """Accept common provider envelopes while keeping the internal contract strict."""

    candidates = _nested_decision_objects(data)
    for candidate in candidates:
        tool_calls = candidate.get("tool_calls") or candidate.get("calls")
        if tool_calls:
            return {
                "type": "tool_call",
                "summary": candidate.get("summary", data.get("summary", "")),
                "tool_calls": tool_calls,
            }
    for candidate in candidates:
        answer: str | None = None
        for key in ("answer", "text", "content", "reply", "output"):
            value = candidate.get(key)
            if isinstance(value, str) and value.strip():
                answer = value
                break
        if answer:
            return {
                "type": "final",
                "summary": candidate.get("summary", data.get("summary", "")),
                "answer": str(answer),
                "sources": candidate.get("sources", data.get("sources", [])),
            }
    return data


def _nested_decision_objects(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the top-level object and common nested response envelopes."""

    candidates: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = [data]
    while pending:
        current = pending.pop(0)
        candidates.append(current)
        for key in ("payload", "data", "result", "response", "message"):
            nested = current.get(key)
            if isinstance(nested, dict):
                pending.append(nested)
    return candidates


class RuleBasedGateway(ModelGateway):
    """Offline gateway used for demos and tests when no provider key is configured."""

    provider = "mock"

    def __init__(self, settings: Settings):
        self.model = settings.default_model

    async def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], model: str | None = None
    ) -> ModelResponse:
        started = time.perf_counter()
        user_text = ""
        observations: list[str] = []
        for message in messages:
            role = message.get("role")
            content = str(message.get("content", ""))
            if role == "user":
                user_text = content
            elif role == "tool":
                observations.append(content)
        if observations:
            answer = "已完成工具调用。\n" + "\n".join(f"- {item[:1500]}" for item in observations[-5:])
            decision: Decision = FinalDecision(
                type="final", summary="根据工具观察生成回答", answer=answer, sources=[]
            )
        else:
            decision = self._choose_action(user_text, tools)
        content = decision.model_dump_json()
        return ModelResponse(
            content=content,
            provider=self.provider,
            model=model or self.model,
            prompt_tokens=max(1, sum(len(str(item.get("content", ""))) for item in messages) // 4),
            completion_tokens=max(1, len(content) // 4),
            latency_ms=int((time.perf_counter() - started) * 1000),
            finish_reason="stop",
        )

    def _choose_action(self, text: str, tools: list[dict[str, Any]]) -> Decision:
        lowered = text.lower()
        available = {item.get("name") for item in tools}
        if "calculator" in available and self._looks_like_calculation(lowered):
            expression = self._extract_expression(text)
            return ToolDecision(
                type="tool_call", summary="需要计算表达式", tool_calls=[ToolCall(name="calculator", arguments={"expression": expression})]
            )
        if "current_time" in available and any(
            marker in lowered for marker in ("current time", "what time", "现在几点", "当前时间", "时间")
        ):
            timezone = "UTC"
            for candidate in ("Asia/Shanghai", "America/New_York", "Europe/London"):
                if candidate.lower() in lowered:
                    timezone = candidate
                    break
            return ToolDecision(
                type="tool_call", summary="需要查询当前时间", tool_calls=[ToolCall(name="current_time", arguments={"timezone": timezone})]
            )
        if "fetch_url" in available and re.search(r"https?://\S+", text):
            match = re.search(r"https?://\S+", text)
            url = match.group(0).rstrip(".,)]") if match else ""
            return ToolDecision(
                type="tool_call", summary="需要读取网页", tool_calls=[ToolCall(name="fetch_url", arguments={"url": url})]
            )
        if "read_local_file" in available and any(
            marker in lowered for marker in ("read file", "读取文件", "打开文件", "read_local_file")
        ):
            match = re.search(r"(?:file|文件)[：:\s]+([^\s]+)", text, re.IGNORECASE)
            path = match.group(1) if match else "README.md"
            return ToolDecision(
                type="tool_call", summary="需要读取项目文件", tool_calls=[ToolCall(name="read_local_file", arguments={"path": path})]
            )
        if "web_search" in available and any(
            marker in lowered for marker in ("search", "research", "compare", "搜索", "查找", "比较", "研究")
        ):
            return ToolDecision(
                type="tool_call", summary="需要搜索资料", tool_calls=[ToolCall(name="web_search", arguments={"query": text})]
            )
        return FinalDecision(
            type="final",
            summary="无需工具即可回答",
            answer=f"这是一个本地 Agent Runtime 演示。你的请求是：{text}",
            sources=[],
        )

    @staticmethod
    def _looks_like_calculation(text: str) -> bool:
        if any(word in text for word in ("calculate", "compute", "计算", "多少", "等于")):
            return bool(re.search(r"\d\s*[+\-*/%()]", text)) or bool(re.search(r"[+\-*/]\s*\d", text))
        return bool(re.fullmatch(r"[\d\s+\-*/%.()]+", text))

    @staticmethod
    def _extract_expression(text: str) -> str:
        match = re.search(r"[\d][\d\s+\-*/%.()]*", text)
        return match.group(0).strip() if match else text.strip()


class OpenAICompatibleGateway(ModelGateway):
    provider = "openai-compatible"

    def __init__(self, settings: Settings):
        self.settings = settings
        self.model = settings.default_model

    async def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], model: str | None = None
    ) -> ModelResponse:
        started = time.perf_counter()
        request_messages = self._prepare_messages(messages, model=model)
        payload: dict[str, Any] = {
            "model": model or self.model,
            "messages": request_messages,
            "temperature": self.settings.temperature,
            "response_format": {"type": "json_object"},
        }
        if tools:
            payload["tools"] = [
                {"type": "function", "function": {"name": item["name"], "description": item["description"], "parameters": item["parameters"]}}
                for item in tools
            ]
        headers = {"Authorization": f"Bearer {self.settings.openai_api_key}"}
        url = self.settings.openai_base_url.rstrip("/") + "/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=self.settings.request_timeout) as client:
                response = await client.post(url, json=payload, headers=headers)
                response.raise_for_status()
                data = response.json()
        except httpx.TimeoutException as exc:
            raise GatewayError(f"模型请求超时: {exc}", retryable=True) from exc
        except httpx.HTTPStatusError as exc:
            retryable = exc.response.status_code == 429 or exc.response.status_code >= 500
            raise GatewayError(f"模型请求失败 ({exc.response.status_code})", retryable=retryable) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise GatewayError(f"模型请求失败: {exc}", retryable=True) from exc
        try:
            choice = data["choices"][0]
            message = choice["message"]
            content, native_tool_calls, reasoning_content = _normalize_openai_message(message)
            usage = data.get("usage") or {}
        except (KeyError, IndexError, TypeError) as exc:
            raise GatewayError("模型响应格式不符合 OpenAI-compatible 协议") from exc
        return ModelResponse(
            content=content,
            tool_calls=native_tool_calls,
            reasoning_content=reasoning_content,
            provider=self.provider,
            model=model or self.model,
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            latency_ms=int((time.perf_counter() - started) * 1000),
            finish_reason=str(choice.get("finish_reason", "stop")),
        )

    def _prepare_messages(
        self, messages: list[dict[str, Any]], *, model: str | None = None
    ) -> list[dict[str, Any]]:
        """Avoid replaying stale assistant messages as thinking-mode continuations.

        DeepSeek requires ``reasoning_content`` on assistant messages generated in
        thinking mode. We intentionally do not persist that private chain, so old
        assistant answers are represented as user-visible history instead. The
        active in-memory tool turn still carries its opaque continuation and is
        preserved unchanged.
        """

        provider_model = (model or self.model).lower()
        hostname = (urlparse(self.settings.openai_base_url).hostname or "").lower()
        if "deepseek" not in hostname and "deepseek" not in provider_model:
            return messages
        prepared: list[dict[str, Any]] = []
        native_call_ids: set[str] = set()
        for message in messages:
            item = dict(message)
            role = item.get("role")
            if role == "assistant" and not item.get("reasoning_content"):
                calls = item.get("tool_calls") or []
                if calls:
                    call_names = ", ".join(
                        str((call.get("function") or {}).get("name", "tool"))
                        for call in calls
                        if isinstance(call, dict)
                    )
                    item = {
                        "role": "user",
                        "content": f"历史助手工具动作（{call_names or 'tool'}），仅供参考。",
                    }
                elif str(item.get("content", "")).strip():
                    item = {
                        "role": "user",
                        "content": f"历史助手回答（仅供参考）：{item['content']}",
                    }
            if item.get("role") == "assistant":
                for call in item.get("tool_calls") or []:
                    if isinstance(call, dict) and call.get("id"):
                        native_call_ids.add(str(call["id"]))
            if role == "tool":
                tool_call_id = str(item.get("tool_call_id") or "")
                if tool_call_id not in native_call_ids:
                    item = {
                        "role": "user",
                        "content": f"历史工具观察（仅供参考）：{item.get('content', '')}",
                    }
                else:
                    native_call_ids.discard(tool_call_id)
            prepared.append(item)
        return prepared


def normalize_openai_message(message: dict[str, Any]) -> tuple[str, list[ToolCall]]:
    """Normalize an OpenAI-compatible assistant message to Atlas's JSON protocol."""

    content, tool_calls, _ = _normalize_openai_message(message)
    return content, tool_calls


def _normalize_openai_message(
    message: dict[str, Any],
) -> tuple[str, list[ToolCall], str | None]:
    """Normalize an assistant message and retain provider continuation in memory only."""

    raw_content = message.get("content") or ""
    if isinstance(raw_content, list):
        raw_content = "".join(
            str(part.get("text", "")) for part in raw_content if isinstance(part, dict)
        )
    content = str(raw_content)
    reasoning_content = message.get("reasoning_content")
    if reasoning_content is not None and not isinstance(reasoning_content, str):
        reasoning_content = str(reasoning_content)
    tool_calls: list[ToolCall] = []
    for index, item in enumerate(message.get("tool_calls") or []):
        if not isinstance(item, dict):
            raise DecisionValidationError("模型 tool_calls 项必须是对象")
        function = item.get("function") or {}
        if not isinstance(function, dict) or not function.get("name"):
            raise DecisionValidationError("模型 tool_calls 缺少 function.name")
        raw_arguments = function.get("arguments") or {}
        if isinstance(raw_arguments, str):
            try:
                arguments = json.loads(raw_arguments) if raw_arguments.strip() else {}
            except json.JSONDecodeError as exc:
                raise DecisionValidationError(
                    f"工具 {function['name']} 的 arguments 不是合法 JSON: {exc.msg}"
                ) from exc
        elif isinstance(raw_arguments, dict):
            arguments = raw_arguments
        else:
            raise DecisionValidationError(f"工具 {function['name']} 的 arguments 类型无效")
        if not isinstance(arguments, dict):
            raise DecisionValidationError(f"工具 {function['name']} 的 arguments 必须是对象")
        tool_calls.append(
            ToolCall(
                name=str(function["name"]),
                arguments=arguments,
                call_id=str(item.get("id") or f"call-{index + 1}"),
            )
        )
    if tool_calls:
        content = ToolDecision(
            type="tool_call",
            summary="模型请求调用工具",
            tool_calls=tool_calls,
        ).model_dump_json()
    elif not content.strip() and str(message.get("role", "assistant")) == "assistant":
        if reasoning_content and reasoning_content.strip():
            raise DecisionValidationError(
                "模型只返回了 reasoning_content，没有返回最终 content 或 tool_calls"
            )
        raise DecisionValidationError("模型返回了空内容，且没有可用的 tool_calls")
    return content, tool_calls, reasoning_content


class FailoverGateway(ModelGateway):
    """Try the configured fallback exactly once for retryable provider failures."""

    def __init__(self, primary: ModelGateway, fallback: ModelGateway):
        self.primary = primary
        self.fallback = fallback
        self.provider = primary.provider
        self.model = primary.model

    async def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], model: str | None = None
    ) -> ModelResponse:
        try:
            return await self.primary.complete(messages, tools, model)
        except GatewayError as exc:
            if not exc.retryable:
                raise
            response = await self.fallback.complete(messages, tools, None)
            return response.model_copy(
                update={
                    "finish_reason": f"fallback:{response.finish_reason}",
                    "latency_ms": response.latency_ms,
                }
            )

    async def summarize(self, messages: list[dict[str, Any]]) -> str:
        return await self.primary.summarize(messages)

    async def evaluate(self, task: str, state: dict[str, Any]) -> dict[str, Any]:
        return await self.primary.evaluate(task, state)

    async def reflect(self, failure: str, state: dict[str, Any]) -> Reflection:
        return await self.primary.reflect(failure, state)


def _build_provider(settings: Settings, provider: str, model: str) -> ModelGateway:
    if provider == "openai-compatible":
        gateway = OpenAICompatibleGateway(settings)
        gateway.model = model
        return gateway
    fallback = RuleBasedGateway(settings)
    fallback.model = model
    return fallback


def build_gateway(settings: Settings) -> ModelGateway:
    primary = _build_provider(settings, settings.default_provider, settings.default_model)
    if settings.fallback_provider == settings.default_provider:
        return primary
    fallback = _build_provider(settings, settings.fallback_provider, settings.fallback_model)
    return FailoverGateway(primary, fallback)
