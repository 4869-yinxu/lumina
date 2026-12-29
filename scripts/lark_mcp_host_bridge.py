"""macOS 宿主机 lark-mcp 桥接守护服务（stdio -> Streamable HTTP）。

`@larksuiteoapi/lark-mcp` 仅在 `stdio` 模式下启用 `LarkAuthHandlerLocal` 与
`authStore.getLocalAccessToken(appId)`（读取并自动续期 macOS Keychain 中的飞书
`user_access_token`），而其内置 `-m streamable` 模式走多租户远程 OAuth 2.1 且要求 HTTPS Issuer。
本桥接进程在宿主机以 `stdio` 子进程托管 `lark-mcp`，并在 `http://0.0.0.0:8790/mcp`
暴露标准 MCP Streamable HTTP 端点供 Docker 容器内的 Lumina (`host.docker.internal:8790/mcp`) 连接。
"""

from __future__ import annotations

import contextlib
import hmac
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import mcp.types as types
import uvicorn
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import (
    StreamableHTTPSessionManager,
    TransportSecuritySettings,
)
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from lumina.mcp_client import McpClient  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("lumina.lark_bridge")

READONLY_LARK_TOOLS: frozenset[str] = frozenset(
    {
        "wiki_v2_space_getNode",
        "wiki_v2_spaceNode_list",
        "wiki_v1_node_search",
        "docx_v1_documentBlock_list",
        "docx_v1_document_rawContent",
        "docx_builtin_search",
        "bitable_v1_appTable_list",
        "bitable_v1_appTableField_list",
        "bitable_v1_appTableRecord_search",
    }
)


def load_host_lark_stdio_spec() -> tuple[str, list[str], dict[str, str]]:
    cfg_file = Path(
        os.environ.get(
            "LARK_MCP_CONFIG_JSON",
            str(Path.home() / ".gemini" / "antigravity" / "mcp_config.json"),
        )
    )
    data = json.loads(cfg_file.read_text(encoding="utf-8"))
    spec = (data.get("mcpServers") or {}).get("lark-mcp")
    if not spec:
        raise RuntimeError(f"lark-mcp entry not found in {cfg_file}")
    cmd = str(spec.get("command") or "npx")
    if cmd == "npx" and Path("/usr/local/bin/npx").exists():
        cmd = "/usr/local/bin/npx"
    args = [str(a) for a in (spec.get("args") or [])]
    # Note: omit --oauth in headless LaunchAgent stdio daemon if port 3000 is busy,
    # Wait: keep original args except strip any accidental -m/--mode/--host/-p/--port
    clean_args: list[str] = []
    skip = False
    for a in args:
        if skip:
            skip = False
            continue
        if a in ("-m", "--mode", "--host", "-p", "--port"):
            skip = True
            continue
        clean_args.append(a)
    env = {str(k): str(v) for k, v in (spec.get("env") or {}).items()}
    return cmd, clean_args, env


def build_bridge_asgi_app(
    upstream: McpClient,
    allowed_tools: set[str] | frozenset[str] | None = READONLY_LARK_TOOLS,
    bridge_token: str | None = None,
):
    server = Server("lumina-lark-mcp-bridge")

    @server.list_tools()
    async def handle_list_tools() -> list[types.Tool]:
        raw_tools = await upstream.list_tools()
        out: list[types.Tool] = []
        for t in raw_tools:
            if allowed_tools is not None and t.name not in allowed_tools:
                continue
            schema = (
                getattr(t, "inputSchema", None)
                or getattr(t, "input_schema", None)
                or {"type": "object", "properties": {}}
            )
            out.append(
                types.Tool(
                    name=t.name,
                    description=getattr(t, "description", "") or "",
                    inputSchema=schema,
                )
            )
        return out

    @server.call_tool()
    async def handle_call_tool(
        name: str, arguments: dict[str, Any] | None
    ) -> list[types.TextContent]:
        if allowed_tools is not None and name not in allowed_tools:
            raise RuntimeError(f"Tool '{name}' is blocked by read-only host bridge policy")
        res = await upstream.call_tool(name, arguments or {})
        if isinstance(res, dict) and (
            res.get("is_error") or ("error" in res and len(res) == 1)
        ):
            raise RuntimeError(str(res.get("error") or res))
        text = (
            res.get("result")
            if isinstance(res, dict) and set(res.keys()) == {"result"} and isinstance(res["result"], str)
            else json.dumps(res, ensure_ascii=False)
        )
        return [types.TextContent(type="text", text=text)]

    session_manager = StreamableHTTPSessionManager(
        app=server,
        json_response=True,
        stateless=True,
        security_settings=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[
                "127.0.0.1:*",
                "localhost:*",
                "host.docker.internal:*",
            ],
        ),
    )

    async def health(_request):
        return JSONResponse({"ok": upstream.session is not None, "name": upstream.name})

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette):
        await upstream.start()
        tools = await upstream.list_tools()
        logger.info("Upstream lark-mcp connected via stdio (%d tools)", len(tools))
        async with session_manager.run():
            try:
                yield
            finally:
                await upstream.close()

    starlette_app = Starlette(
        lifespan=lifespan,
        routes=[
            Route("/health", endpoint=health, methods=["GET"]),
        ],
    )
    return _McpBridgeASGI(starlette_app, session_manager, lifespan, bridge_token=bridge_token)


class _McpBridgeASGI:
    def __init__(
        self,
        starlette_app: Starlette,
        session_manager: StreamableHTTPSessionManager,
        lifespan_fn=None,
        *,
        bridge_token: str | None = None,
    ):
        self._starlette = starlette_app
        self._session_manager = session_manager
        self._lifespan_fn = lifespan_fn
        self._bridge_token = (bridge_token or "").strip()

    @contextlib.asynccontextmanager
    async def lifespan_context(self):
        if self._lifespan_fn is not None:
            async with self._lifespan_fn(self._starlette):
                yield
        else:
            yield

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = (scope.get("path") or "").rstrip("/")
            if path == "/mcp":
                if self._bridge_token:
                    auth_val = ""
                    for hk, hv in scope.get("headers") or []:
                        if hk.lower() == b"authorization":
                            auth_val = hv.decode("latin-1", errors="ignore").strip()
                            break
                    expected = f"Bearer {self._bridge_token}"
                    if not hmac.compare_digest(auth_val, expected):
                        resp = JSONResponse({"error": "unauthorized"}, status_code=401)
                        await resp(scope, receive, send)
                        return
                await self._session_manager.handle_request(scope, receive, send)
                return
        await self._starlette(scope, receive, send)


def main() -> None:
    host = os.environ.get("LARK_BRIDGE_HOST", "127.0.0.1")
    port = int(os.environ.get("LARK_BRIDGE_PORT", "8790"))
    bridge_token = os.environ.get("LARK_BRIDGE_TOKEN", "").strip()
    if not bridge_token:
        raise RuntimeError("LARK_BRIDGE_TOKEN environment variable is required")
    cmd, args, env = load_host_lark_stdio_spec()
    upstream = McpClient(
        name="lark",
        command=cmd,
        args=args,
        env=env,
        transport="stdio",
        call_timeout=60.0,
    )
    asgi_app = build_bridge_asgi_app(upstream, bridge_token=bridge_token)
    uvicorn.run(asgi_app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
