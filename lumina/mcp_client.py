from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

import anyio
import yaml

from lumina.tools.registry import Tool

logger = logging.getLogger("lumina")

_ENV_RE = re.compile(r"\$\{([A-Za-z0-9_]+)\}")


def _resolve(value: Any, env: dict) -> Any:
    if isinstance(value, str) and "${" in value:
        return _ENV_RE.sub(lambda m: str(env.get(m.group(1), "")), value)
    return value


class McpClient:
    """多传输协议（stdio / sse / streamable_http）托管 MCP 客户端。

    每个实例由独立的后台守护 Task 持有 AsyncExitStack，确保跨 Task 关闭（如从 FastAPI 路由
    停止启动期创建的连接）绝不触发 anyio CancelScope 异常，并支持调用超时与断线自动重连。
    """

    def __init__(
        self,
        name: str,
        command: str = "",
        args: list[str] | None = None,
        env: dict | None = None,
        *,
        transport: str = "stdio",
        url: str = "",
        headers: dict[str, str] | None = None,
        groups: list[str] | None = None,
        risk: str = "safe",
        call_timeout: float = 45.0,
    ):
        self.name = name
        self.command = command
        self.args = list(args or [])
        self.env = dict(env or {})
        self.transport = (transport or ("streamable_http" if url else "stdio")).lower()
        self.url = url or ""
        self.headers = dict(headers or {})
        self.groups = [str(g).strip() for g in (groups or []) if str(g).strip()]
        self.risk = risk or "safe"
        self.call_timeout = call_timeout

        self.session = None
        self._runner_task: asyncio.Task | None = None
        self._stop_event: asyncio.Event | None = None
        self._reconnect_lock = asyncio.Lock()

    @classmethod
    def from_config(cls, scfg: dict) -> "McpClient":
        url = str(scfg.get("url") or "")
        transport = str(scfg.get("transport") or ("streamable_http" if url else "stdio"))
        return cls(
            name=str(scfg.get("name") or ""),
            command=str(scfg.get("command") or ""),
            args=list(scfg.get("args") or []),
            env=dict(scfg.get("env") or {}),
            transport=transport,
            url=url,
            headers=dict(scfg.get("headers") or {}),
            groups=list(scfg.get("groups") or []),
            risk=str(scfg.get("risk") or "safe"),
            call_timeout=float(scfg.get("timeout") or 45.0),
        )

    async def _open_transport(self, stack: contextlib.AsyncExitStack) -> tuple[Any, Any]:
        t = self.transport
        if t in ("streamable_http", "streamable", "http"):
            import importlib

            sh = importlib.import_module("mcp.client.streamable_http")

            if hasattr(sh, "streamable_http_client"):
                http_client = None
                if self.headers and hasattr(sh, "create_mcp_http_client"):
                    http_client = await stack.enter_async_context(
                        sh.create_mcp_http_client(headers=self.headers)
                    )
                res = await stack.enter_async_context(
                    sh.streamable_http_client(self.url, http_client=http_client)
                )
            else:
                res = await stack.enter_async_context(
                    sh.streamablehttp_client(self.url, headers=self.headers or None)
                )
            return res[0], res[1]
        if t == "sse":
            from mcp.client.sse import sse_client

            read, write = await stack.enter_async_context(
                sse_client(self.url, headers=self.headers or None)
            )
            return read, write

        from mcp import StdioServerParameters
        from mcp.client.stdio import stdio_client

        full_env = {**os.environ, **{k: str(v) for k, v in self.env.items()}}
        params = StdioServerParameters(
            command=self.command,
            args=self.args,
            env=full_env,
        )
        read, write = await stack.enter_async_context(stdio_client(params))
        return read, write

    async def _open_session(self, stack: contextlib.AsyncExitStack, read: Any, write: Any):
        from mcp import ClientSession

        return await stack.enter_async_context(ClientSession(read, write))

    async def _lifecycle_loop(
        self, ready_fut: asyncio.Future, stop_event: asyncio.Event
    ) -> None:
        try:
            async with contextlib.AsyncExitStack() as stack:
                read, write = await self._open_transport(stack)
                session = await self._open_session(stack, read, write)
                await asyncio.wait_for(session.initialize(), timeout=30.0)
                self.session = session
                if not ready_fut.done():
                    ready_fut.set_result(True)
                await stop_event.wait()
        except Exception as e:  # noqa: BLE001
            if not ready_fut.done():
                ready_fut.set_exception(e)
            else:
                logger.warning("MCP '%s' background session exited: %s", self.name, e)
        finally:
            self.session = None

    async def start(self) -> None:
        if self._runner_task and not self._runner_task.done() and self.session is not None:
            return
        await self.close()
        loop = asyncio.get_running_loop()
        ready_fut = loop.create_future()
        stop_event = asyncio.Event()
        self._stop_event = stop_event
        self._runner_task = asyncio.create_task(
            self._lifecycle_loop(ready_fut, stop_event),
            name=f"mcp-runner-{self.name}",
        )
        try:
            await asyncio.wait_for(ready_fut, timeout=35.0)
        except Exception:
            await self.close()
            raise

    async def close(self) -> None:
        task = self._runner_task
        stop_ev = self._stop_event
        self._runner_task = None
        self._stop_event = None
        if stop_ev is not None:
            stop_ev.set()
        if task is not None:
            try:
                await asyncio.wait_for(task, timeout=10.0)
            except asyncio.TimeoutError:
                task.cancel()
                with contextlib.suppress(Exception, asyncio.CancelledError):
                    await task
            except Exception:  # noqa: BLE001
                pass
        self.session = None

    async def list_tools(self) -> list:
        if self.session is None:
            await self.start()
        result = await asyncio.wait_for(self.session.list_tools(), timeout=30.0)
        return result.tools

    @staticmethod
    def _format_result(result: Any) -> Any:
        parts: list[str] = []
        attachments: list[dict] = []
        for c in getattr(result, "content", None) or []:
            t = getattr(c, "text", None)
            if t is not None:
                parts.append(str(t))
            elif getattr(c, "type", None):
                attachments.append(
                    {
                        "type": getattr(c, "type", ""),
                        "mimeType": getattr(c, "mimeType", ""),
                        "uri": getattr(c, "uri", ""),
                    }
                )
        text = "\n".join(p for p in parts if p)
        if getattr(result, "isError", False):
            return {"error": text or "MCP tool returned error", "is_error": True}
        if text:
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return parsed
                return {"result": parsed}
            except Exception:  # noqa: BLE001
                out: dict[str, Any] = {"result": text}
                if attachments:
                    out["attachments"] = attachments
                return out
        return {"result": "", "attachments": attachments} if attachments else {"result": ""}

    async def call_tool(self, name: str, arguments: dict) -> Any:
        recoverable = (
            BrokenPipeError,
            ConnectionError,
            EOFError,
            anyio.ClosedResourceError,
            anyio.BrokenResourceError,
        )
        for attempt in range(2):
            if self.session is None:
                async with self._reconnect_lock:
                    if self.session is None:
                        await self.start()
            cur_session = self.session
            try:
                result = await asyncio.wait_for(
                    cur_session.call_tool(name, arguments),
                    timeout=self.call_timeout,
                )
                return self._format_result(result)
            except asyncio.TimeoutError:
                raise
            except recoverable as e:
                if attempt == 1:
                    raise
                logger.warning("MCP '%s' connection lost (%s), reconnecting once...", self.name, e)
                async with self._reconnect_lock:
                    if self.session is cur_session or self.session is None:
                        await self.close()
                        await self.start()
        raise RuntimeError(f"MCP '{self.name}' call_tool failed")


def read_raw_mcp_config(path: str) -> list[dict]:
    """读取未展开 `${ENV}` 占位符的原始 MCP 配置列表，专供安全写回磁盘使用。"""
    if not path or not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    except Exception:  # noqa: BLE001
        return []
    servers = cfg.get("servers", []) or []
    return [dict(s) for s in servers if isinstance(s, dict)]


def save_raw_mcp_config(path: str, servers: list[dict]) -> None:
    """将原始 MCP 配置列表原子化写回 YAML，保留 `${ENV}` 占位符不泄露明文密钥。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".yaml.tmp")
    tmp.write_text(
        yaml.safe_dump({"servers": servers}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    os.replace(tmp, p)


def load_mcp_config(path: str) -> list[dict]:
    """读取并在内存中展开 `${ENV}` 环境变量，仅供运行时连接使用。"""
    raw_servers = read_raw_mcp_config(path)
    resolved = []
    for s in raw_servers:
        item = dict(s)
        item["url"] = _resolve(item.get("url", ""), os.environ)
        env = {}
        for k, v in (item.get("env") or {}).items():
            env[k] = _resolve(v, os.environ)
        item["env"] = env
        headers = {}
        for k, v in (item.get("headers") or {}).items():
            headers[k] = _resolve(v, os.environ)
        item["headers"] = headers
        resolved.append(item)
    return resolved


def sanitize_mcp_tool_name(server_name: str, remote_tool_name: str) -> str:
    raw = f"mcp_{server_name}_{remote_tool_name}"
    clean = re.sub(r"[^a-zA-Z0-9_-]", "_", raw)
    if len(clean) <= 64:
        return clean
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]
    return f"{clean[:55]}_{digest}"


def mcp_tool_to_agent_tool(
    client: McpClient,
    t: Any,
    risk: str | None = None,
    allowed_groups: set[str] | None = None,
) -> Tool:
    schema = getattr(t, "inputSchema", None) or getattr(t, "input_schema", None) or {}
    parameters = {
        "type": "object",
        "properties": schema.get("properties", {}),
        "required": schema.get("required", []),
    }
    remote_name = t.name
    agent_tool_name = sanitize_mcp_tool_name(client.name, remote_name)
    effective_risk = risk or getattr(client, "risk", "safe") or "safe"
    effective_groups = (
        set(allowed_groups)
        if allowed_groups is not None
        else (set(client.groups) if getattr(client, "groups", None) else None)
    )

    async def run(arguments: dict, context: dict | None = None) -> dict:
        return await client.call_tool(remote_name, arguments)

    return Tool(
        name=agent_tool_name,
        description=f"[MCP:{client.name}] {getattr(t, 'description', '') or ''}",
        parameters=parameters,
        risk=effective_risk,
        category=f"MCP:{client.name}",
        run_func=run,
        source="mcp",
        mcp_server=client.name,
        allowed_groups=effective_groups,
    )
