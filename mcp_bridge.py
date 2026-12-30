"""MCP client bridge: JARVIS tools can be provided by MCP servers.

Servers are configured in JARVIS_MCP_SERVERS (inline JSON) or
JARVIS_MCP_SERVERS_FILE (default data/mcp_servers.json, see
mcp_servers.example.json). Each tool is exposed to the model as
``mcp__<server>__<tool>`` and executed through the same validation,
approval-gate, timeout and action-log path as built-in tools: tools whose
server listing advertises ``readOnlyHint`` run directly; everything else
needs Sir's on-screen approval with the full arguments shown.

Transport is stdio only (local processes Sir configured himself). A fresh
session is opened per discovery/call and closed afterwards — slower than a
kept-alive session, but there is no long-lived child process to babysit,
leak, or outlive a crashed server for the next 100 years. Discovery is
cached for 120 seconds so a chat turn does not respawn servers per round.

Requires the optional `mcp` package (requirements-local.txt); when it is
absent every entry point fails plainly instead of pretending.
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any

from config import CONFIG

DISCOVERY_TTL_SECONDS = 120
CALL_TIMEOUT_SECONDS = 25.0
DISCOVER_TIMEOUT_SECONDS = 20.0

_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


class MCPBridgeError(Exception):
    pass


def mcp_available() -> bool:
    import importlib.util

    return importlib.util.find_spec("mcp") is not None


def configured_servers() -> list[dict[str, Any]]:
    return CONFIG.mcp_servers


def _server_params(server: dict[str, Any]):
    from mcp import StdioServerParameters

    env = {**os.environ}
    env.update({str(k): str(v) for k, v in (server.get("env") or {}).items()})
    return StdioServerParameters(command=server["command"], args=list(server.get("args") or []), env=env)


async def _discover_server(server: dict[str, Any]) -> list[dict[str, Any]]:
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client

    tools: list[dict[str, Any]] = []
    async with stdio_client(_server_params(server)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listing = await session.list_tools()
            for tool in listing.tools or []:
                annotations = getattr(tool, "annotations", None)
                if isinstance(annotations, dict):
                    read_only = bool(annotations.get("readOnlyHint") or annotations.get("read_only_hint"))
                elif annotations is not None:
                    read_only = bool(
                        getattr(annotations, "readOnlyHint", False)
                        or getattr(annotations, "read_only_hint", False)
                    )
                else:
                    read_only = False
                schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None)
                tools.append({
                    "server": server["name"],
                    "name": tool.name,
                    "description": (getattr(tool, "description", None) or "")[:500],
                    "input_schema": schema or {"type": "object", "properties": {}},
                    "read_only": read_only,
                })
    return tools


async def _call_server(server: dict[str, Any], tool_name: str, arguments: dict[str, Any]) -> Any:
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client

    async with stdio_client(_server_params(server)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments)
            return result


def discover_tools(force: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    """Return (tools, errors). Tools carry server/name/read_only/schema."""
    servers = configured_servers()
    if not servers:
        return [], []
    if not mcp_available():
        return [], ["MCP client package is not installed (pip install -r requirements-local.txt)."]
    tools: list[dict[str, Any]] = []
    errors: list[str] = []
    now = time.monotonic()
    for server in servers:
        name = server["name"]
        cached = _cache.get(name)
        if cached and not force and (now - cached[0]) < DISCOVERY_TTL_SECONDS:
            tools.extend(cached[1])
            continue
        try:
            found = asyncio.run(asyncio.wait_for(_discover_server(server), timeout=DISCOVER_TIMEOUT_SECONDS))
            _cache[name] = (now, found)
            tools.extend(found)
        except Exception as exc:  # noqa: BLE001 - one dead server must not hide the others
            errors.append(f"MCP server '{name}' discovery failed ({exc.__class__.__name__}).")
    return tools, errors


def find_tool(server_name: str, tool_name: str) -> dict[str, Any] | None:
    tools, _errors = discover_tools()
    for tool in tools:
        if tool["server"] == server_name and tool["name"] == tool_name:
            return tool
    return None


def tool_definitions() -> list[dict[str, Any]]:
    """OpenAI-function definitions for every discovered MCP tool."""
    tools, _errors = discover_tools()
    definitions: list[dict[str, Any]] = []
    for tool in tools:
        definitions.append({
            "type": "function",
            "function": {
                "name": exposed_name(tool["server"], tool["name"]),
                "description": f"[MCP:{tool['server']}] {tool['description'] or tool['name']}".strip(),
                "parameters": tool["input_schema"] if isinstance(tool["input_schema"], dict) else {"type": "object", "properties": {}},
            },
        })
    return definitions


def exposed_name(server: str, tool: str) -> str:
    return f"mcp__{server}__{tool}"


def parse_exposed_name(name: str) -> tuple[str, str] | None:
    if not name.startswith("mcp__"):
        return None
    rest = name[len("mcp__"):]
    if "__" not in rest:
        return None
    server, tool = rest.split("__", 1)
    if not server or not tool:
        return None
    return server, tool


def _stringify_content(result: Any) -> Any:
    content = getattr(result, "content", None)
    if content is None and isinstance(result, dict):
        content = result.get("content")
    parts: list[str] = []
    for item in content or []:
        text = getattr(item, "text", None)
        if text is not None:
            parts.append(str(text))
        elif isinstance(item, dict) and "text" in item:
            parts.append(str(item["text"]))
        else:
            parts.append(str(item))
    structured = getattr(result, "structuredContent", None) or getattr(result, "structured_content", None)
    if structured is None and isinstance(result, dict):
        structured = result.get("structuredContent") or result.get("structured_content")
    if isinstance(result, dict):
        is_error = bool(result.get("isError") or result.get("is_error"))
    else:
        is_error = bool(getattr(result, "isError", False) or getattr(result, "is_error", False))
    return {"text": "\n".join(parts)[:12000], "structured": structured, "is_error": is_error}


def call_tool(server_name: str, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Call one MCP tool on a fresh session. Returns a plain result dict."""
    server = next((s for s in configured_servers() if s["name"] == server_name), None)
    if server is None:
        raise MCPBridgeError(f"MCP server '{server_name}' is not configured.")
    if not mcp_available():
        raise MCPBridgeError("MCP client package is not installed (pip install -r requirements-local.txt).")
    try:
        result = asyncio.run(asyncio.wait_for(
            _call_server(server, tool_name, arguments), timeout=CALL_TIMEOUT_SECONDS
        ))
    except TimeoutError as exc:
        raise MCPBridgeError(f"MCP tool '{tool_name}' on '{server_name}' timed out.") from exc
    except Exception as exc:  # noqa: BLE001 - server errors are reported, never hidden
        raise MCPBridgeError(f"MCP tool '{tool_name}' on '{server_name}' failed ({exc.__class__.__name__}).") from exc
    payload = _stringify_content(result)
    if payload["is_error"]:
        raise MCPBridgeError(f"MCP tool '{tool_name}' on '{server_name}' reported an error: {payload['text'][:500]}")
    return payload


def clear_cache() -> None:
    _cache.clear()
