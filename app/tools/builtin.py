"""Safe built-in tools included in the first runtime release."""

from __future__ import annotations

import ast
import ipaddress
import math
import re
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import BaseModel, Field

from app.config import Settings
from app.models.schemas import ToolResult
from app.tools.registry import ToolSpec


class CalculatorInput(BaseModel):
    expression: str = Field(min_length=1, max_length=500)


class CurrentTimeInput(BaseModel):
    timezone: str = Field(default="UTC", max_length=80)


class WebSearchInput(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    max_results: int = Field(default=5, ge=1, le=10)


class FetchURLInput(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    max_chars: int = Field(default=6000, ge=100, le=12000)


class ReadLocalFileInput(BaseModel):
    path: str = Field(min_length=1, max_length=1000)
    max_chars: int = Field(default=6000, ge=100, le=12000)


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        if not math.isfinite(float(node.value)):
            raise ValueError("数值必须是有限值")
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd | ast.USub):
        value = _eval_node(node.operand)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp) and isinstance(
        node.op, ast.Add | ast.Sub | ast.Mult | ast.Div | ast.Pow | ast.Mod | ast.FloorDiv
    ):
        left, right = _eval_node(node.left), _eval_node(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.Pow):
            if abs(right) > 100 or abs(left) > 1_000_000:
                raise ValueError("幂运算规模过大")
            return left**right
        if isinstance(node.op, ast.Mod):
            return left % right
        return left // right
    raise ValueError("表达式仅允许数字和 + - * / // % ** 运算")


async def calculator(arguments: CalculatorInput) -> ToolResult:
    try:
        tree = ast.parse(arguments.expression, mode="eval")
        value = _eval_node(tree.body)
        if not math.isfinite(value):
            raise ValueError("结果不是有限值")
    except (SyntaxError, ValueError, ZeroDivisionError) as exc:
        return ToolResult(success=False, summary="计算失败", content=str(exc), retryable=False)
    rendered = str(int(value)) if value.is_integer() else f"{value:.12g}"
    return ToolResult(
        success=True,
        content=rendered,
        summary=f"计算结果：{rendered}",
        metadata={"expression": arguments.expression},
    )


async def current_time(arguments: CurrentTimeInput) -> ToolResult:
    zone: tzinfo
    try:
        zone = ZoneInfo(arguments.timezone)
    except ZoneInfoNotFoundError:
        fixed_offsets = {"UTC": 0, "Asia/Shanghai": 8, "America/New_York": -5, "Europe/London": 0}
        if arguments.timezone not in fixed_offsets:
            return ToolResult(
                success=False,
                summary="时区无效",
                content=f"未知时区: {arguments.timezone}",
                retryable=False,
            )
        zone = timezone(timedelta(hours=fixed_offsets[arguments.timezone]), arguments.timezone)
    value = datetime.now(UTC).astimezone(zone)
    rendered = value.isoformat(timespec="seconds")
    return ToolResult(success=True, content=rendered, summary=f"{arguments.timezone}: {rendered}")


async def web_search(arguments: WebSearchInput) -> ToolResult:
    # Deliberately deterministic for local demos; a Tavily adapter can implement the same ToolSpec later.
    query = arguments.query.strip()
    results = [
        {
            "title": f"Mock result {index}: {query}",
            "url": f"https://example.com/search/{index}",
            "snippet": f"本地 Mock 搜索结果，主题为“{query}”。",
        }
        for index in range(1, arguments.max_results + 1)
    ]
    return ToolResult(
        success=True,
        content="\n".join(f"{item['title']} | {item['url']} | {item['snippet']}" for item in results),
        summary=f"返回 {len(results)} 条 Mock 搜索结果",
        metadata={"results": results, "untrusted_external_content": True},
    )


def _safe_url(url: str, settings: Settings) -> tuple[bool, str]:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False, "URL 仅允许 http 或 https"
    hostname = parsed.hostname.lower().rstrip(".")
    try:
        address = ipaddress.ip_address(hostname)
        if address.is_private or address.is_loopback or address.is_link_local or address.is_reserved:
            return False, "禁止访问本地或私有网络地址"
    except ValueError:
        if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(".internal"):
            return False, "禁止访问内部域名"
    if settings.allowed_url_domains and not any(
        hostname == domain or hostname.endswith("." + domain) for domain in settings.allowed_url_domains
    ):
        return False, "URL 域名不在允许列表中"
    return True, ""


async def fetch_url(arguments: FetchURLInput, settings: Settings) -> ToolResult:
    allowed, reason = _safe_url(arguments.url, settings)
    if not allowed:
        return ToolResult(success=False, summary="URL 安全策略拒绝", content=reason, retryable=False)
    try:
        async with httpx.AsyncClient(
            timeout=settings.request_timeout,
            follow_redirects=True,
            headers={"User-Agent": "atlas-agent/0.1"},
        ) as client:
            response = await client.get(arguments.url)
            response.raise_for_status()
    except httpx.TimeoutException as exc:
        return ToolResult(success=False, summary="读取网页超时", content=str(exc), retryable=True)
    except httpx.HTTPStatusError as exc:
        retryable = exc.response.status_code == 429 or exc.response.status_code >= 500
        return ToolResult(success=False, summary="读取网页失败", content=str(exc), retryable=retryable)
    except httpx.HTTPError as exc:
        return ToolResult(success=False, summary="读取网页失败", content=str(exc), retryable=True)
    text = re.sub(r"\s+", " ", response.text).strip()
    truncated = len(text) > arguments.max_chars
    text = text[: arguments.max_chars] + ("\n[内容已截断]" if truncated else "")
    return ToolResult(
        success=True,
        content=text,
        summary=f"读取 {response.url}，返回 {len(text)} 个字符",
        truncated=truncated,
        metadata={"url": str(response.url), "status_code": response.status_code, "untrusted_external_content": True},
    )


async def read_local_file(arguments: ReadLocalFileInput, settings: Settings) -> ToolResult:
    root = settings.project_root.resolve()
    target = (root / arguments.path).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return ToolResult(success=False, summary="文件路径被拒绝", content="路径必须位于项目目录内")
    if not target.is_file():
        return ToolResult(success=False, summary="文件不存在", content=str(arguments.path), retryable=False)
    if target.suffix.lower() not in {".txt", ".md", ".py", ".json", ".yaml", ".yml", ".toml", ".csv", ".log"}:
        return ToolResult(success=False, summary="文件类型被拒绝", content="仅允许读取文本文件")
    try:
        text = target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ToolResult(success=False, summary="文件不是 UTF-8 文本", content=str(arguments.path))
    truncated = len(text) > arguments.max_chars
    text = text[: arguments.max_chars] + ("\n[内容已截断]" if truncated else "")
    return ToolResult(
        success=True,
        content=text,
        summary=f"读取项目文件 {arguments.path}",
        truncated=truncated,
        metadata={"path": str(target.relative_to(root))},
    )


def build_builtin_tools(settings: Settings) -> list[ToolSpec]:
    async def fetch(arguments: FetchURLInput) -> ToolResult:
        return await fetch_url(arguments, settings)

    async def read_file(arguments: ReadLocalFileInput) -> ToolResult:
        return await read_local_file(arguments, settings)

    return [
        ToolSpec("calculator", "执行受限数学表达式", CalculatorInput, "low", 5, False, True, calculator),
        ToolSpec("current_time", "返回时区时间", CurrentTimeInput, "low", 5, False, True, current_time),
        ToolSpec("web_search", "执行本地 Mock 网页搜索", WebSearchInput, "low", 10, True, True, web_search),
        ToolSpec("fetch_url", "读取公开网页正文", FetchURLInput, "medium", 20, True, True, fetch),
        ToolSpec("read_local_file", "读取项目目录内文本文件", ReadLocalFileInput, "low", 5, False, True, read_file),
    ]
