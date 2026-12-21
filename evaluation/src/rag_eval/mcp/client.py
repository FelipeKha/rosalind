"""Small client around the official MCP streamable-HTTP SDK."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


class McpToolError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class McpSettings:
    url: str
    bearer_token: str
    timeout: float = 120.0


def _text_content(result: Any) -> str:
    content = getattr(result, "content", None) or []
    for block in content:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            return text
    return ""


def payload_from_result(result: Any) -> dict[str, Any]:
    if getattr(result, "is_error", False):
        message = _text_content(result) or "MCP tool returned an error"
        raise McpToolError(message[:500])
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return structured
    if isinstance(result, dict):
        return result
    text = _text_content(result)
    try:
        decoded = json.loads(text)
    except json.JSONDecodeError as exc:
        raise McpToolError("MCP tool returned non-JSON content") from exc
    if not isinstance(decoded, dict):
        raise McpToolError("MCP tool returned a non-object payload")
    return decoded


class McpConnection:
    def __init__(self, session: ClientSession) -> None:
        self._session = session

    async def list_tools(self) -> list[dict[str, Any]]:
        result = await self._session.list_tools()
        tools: list[dict[str, Any]] = []
        for tool in result.tools:
            schema = getattr(tool, "input_schema", None)
            if schema is None:
                schema = getattr(tool, "inputSchema", {})
            tools.append(
                {
                    "name": tool.name,
                    "description": getattr(tool, "description", None),
                    "input_schema": schema,
                }
            )
        return tools

    async def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        result = await self._session.call_tool(name, arguments=arguments)
        return payload_from_result(result)

    async def search_emails(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return await self.call("search_emails", arguments)


@asynccontextmanager
async def open_connection(settings: McpSettings) -> AsyncIterator[McpConnection]:
    headers = {"Authorization": f"Bearer {settings.bearer_token}"}
    async with httpx2.AsyncClient(
        headers=headers,
        timeout=settings.timeout,
        follow_redirects=True,
    ) as http_client:
        async with streamable_http_client(
            settings.url, http_client=http_client
        ) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                yield McpConnection(session)
