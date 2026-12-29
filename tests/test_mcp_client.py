from __future__ import annotations

import asyncio
import hashlib
import sys
from types import SimpleNamespace

import anyio
import pytest

from lumina.mcp_client import (
    McpClient,
    load_mcp_config,
    mcp_tool_to_agent_tool,
    read_raw_mcp_config,
    save_raw_mcp_config,
)


@pytest.mark.asyncio
async def test_cross_task_start_and_close_no_cancel_scope_error(monkeypatch):
    """复现并验证 anyio TaskGroup 跨 Task 关闭不会抛出 CancelScope RuntimeError。"""
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def fake_stdio_transport(*args, **kwargs):
        async with anyio.create_task_group():
            yield ("read_stream", "write_stream")

    @asynccontextmanager
    async def fake_client_session(read, write):
        class FakeSession:
            async def initialize(self):
                return None

            async def list_tools(self):
                return SimpleNamespace(
                    tools=[
                        SimpleNamespace(
                            name="echo",
                            description="Echo tool",
                            inputSchema={"type": "object", "properties": {}},
                        )
                    ]
                )

            async def call_tool(self, name, arguments):
                return SimpleNamespace(
                    isError=False,
                    content=[SimpleNamespace(text='{"ok": true}')],
                )

        yield FakeSession()

    client = McpClient("mock", command=sys.executable, args=["-c", "pass"])
    monkeypatch.setattr(client, "_open_transport", lambda stack: stack.enter_async_context(fake_stdio_transport()))
    monkeypatch.setattr(client, "_open_session", lambda stack, r, w: stack.enter_async_context(fake_client_session(r, w)))

    # Task A 启动
    async def start_in_task_a():
        await client.start()

    await asyncio.create_task(start_in_task_a())
    tools = await client.list_tools()
    assert len(tools) == 1

    # Task B（完全不同的 asyncio Task，模拟 FastAPI 路由 stop/delete）关闭
    async def close_in_task_b():
        await client.close()

    await asyncio.create_task(close_in_task_b())
    assert client.session is None


@pytest.mark.asyncio
async def test_call_tool_timeout_is_error_and_auto_reconnect(monkeypatch):
    from contextlib import asynccontextmanager

    state = {"connects": 0, "fail_once": True, "mode": "normal"}

    @asynccontextmanager
    async def fake_transport():
        state["connects"] += 1
        yield ("r", "w")

    @asynccontextmanager
    async def fake_session(r, w):
        class S:
            async def initialize(self):
                return None

            async def call_tool(self, name, arguments):
                if state["mode"] == "slow":
                    await asyncio.sleep(0.5)
                if state["mode"] == "is_error":
                    return SimpleNamespace(
                        isError=True,
                        content=[SimpleNamespace(text="permission denied 131006")],
                    )
                if state["fail_once"]:
                    state["fail_once"] = False
                    raise BrokenPipeError("stdio subprocess died")
                return SimpleNamespace(
                    isError=False,
                    content=[SimpleNamespace(text='{"doc": "ok"}')],
                )

        yield S()

    client = McpClient("lark", command="npx", args=[], call_timeout=0.1)
    monkeypatch.setattr(client, "_open_transport", lambda stack: stack.enter_async_context(fake_transport()))
    monkeypatch.setattr(client, "_open_session", lambda stack, r, w: stack.enter_async_context(fake_session(r, w)))

    await client.start()
    # 第一次调用遇 BrokenPipeError 应自动重连一次并成功
    res = await client.call_tool("wiki_get", {})
    assert res == {"doc": "ok"}
    assert state["connects"] == 2

    # result.isError=True 应明确标记 error
    state["mode"] = "is_error"
    err_res = await client.call_tool("wiki_get", {})
    assert err_res["is_error"] is True
    assert "131006" in err_res["error"]

    # 超时保护
    state["mode"] = "slow"
    with pytest.raises(asyncio.TimeoutError):
        await client.call_tool("wiki_get", {})

    await client.close()


def test_raw_mcp_config_preserves_env_placeholders(tmp_path, monkeypatch):
    monkeypatch.setenv("MINERU_API_TOKEN", "super-secret-token-999")
    cfg_file = tmp_path / "mcp_servers.yaml"
    cfg_file.write_text(
        "servers:\n"
        "  - name: mineru\n"
        "    command: mineru-open-mcp\n"
        "    args: []\n"
        "    env:\n"
        "      MINERU_API_TOKEN: ${MINERU_API_TOKEN}\n"
        "    risk: safe\n",
        encoding="utf-8",
    )

    # 运行时加载会解析环境变量
    runtime_list = load_mcp_config(str(cfg_file))
    assert runtime_list[0]["env"]["MINERU_API_TOKEN"] == "super-secret-token-999"

    # 但读写磁盘配置必须保留原始 ${MINERU_API_TOKEN} 占位符，绝不能把明文写回磁盘！
    raw_list = read_raw_mcp_config(str(cfg_file))
    raw_list.append(
        {
            "name": "lark",
            "transport": "streamable_http",
            "url": "http://host.docker.internal:8790/mcp",
            "groups": ["1139553374"],
            "risk": "safe",
        }
    )
    save_raw_mcp_config(str(cfg_file), raw_list)

    saved_text = cfg_file.read_text(encoding="utf-8")
    assert "super-secret-token-999" not in saved_text
    assert "${MINERU_API_TOKEN}" in saved_text
    assert "1139553374" in saved_text


@pytest.mark.asyncio
async def test_mcp_tool_name_sanitized_and_group_scoped():
    called = []

    class DummyClient:
        name = "lark-mcp"
        groups = ["1139553374"]

        async def call_tool(self, orig_name, arguments):
            called.append((orig_name, arguments))
            return {"ok": True}

    long_orig_name = "docx.v1.documentBlock.list/with_extra_very_long_suffix_exceeding_sixty_four_characters"
    remote_tool = SimpleNamespace(
        name=long_orig_name,
        description="列出飞书文档块",
        inputSchema={"type": "object", "properties": {"document_id": {"type": "string"}}, "required": ["document_id"]},
    )
    agent_tool = mcp_tool_to_agent_tool(DummyClient(), remote_tool, risk="safe")
    assert len(agent_tool.name) <= 64
    assert all(ch.isalnum() or ch in "_-" for ch in agent_tool.name)
    assert agent_tool.mcp_server == "lark-mcp"
    assert agent_tool.allowed_groups == {"1139553374"}

    # 调用包装后的 Tool 仍会向远端发送原始未截断名称
    out = await agent_tool.run({"document_id": "doc1"}, None, {"group_id": 1139553374})
    assert out == {"ok": True}
    assert called == [(long_orig_name, {"document_id": "doc1"})]


@pytest.mark.asyncio
async def test_lark_host_bridge_enforces_readonly_allowlist():
    import httpx
    from scripts.lark_mcp_host_bridge import build_bridge_asgi_app

    class FakeUpstream:
        name = "lark"
        session = None

        async def start(self):
            self.session = object()

        async def close(self):
            self.session = None

        async def list_tools(self):
            return [
                SimpleNamespace(
                    name="wiki_v2_space_getNode",
                    description="读取知识库节点",
                    inputSchema={"type": "object", "properties": {}},
                ),
                SimpleNamespace(
                    name="drive_v1_permissionMember_create",
                    description="危险：修改云文档协作者权限",
                    inputSchema={"type": "object", "properties": {}},
                ),
                SimpleNamespace(
                    name="im_v1_chat_list",
                    description="危险：读取私人飞书聊天列表",
                    inputSchema={"type": "object", "properties": {}},
                ),
            ]

        async def call_tool(self, name, arguments):
            return {"called": name, "args": arguments}

    upstream = FakeUpstream()
    app = build_bridge_asgi_app(upstream)
    async with app.lifespan_context():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://host.docker.internal:8790") as hc:
            list_resp = await hc.post(
                "/mcp",
                headers={"Accept": "application/json, text/event-stream"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            )
            assert list_resp.status_code == 200
            tools = list_resp.json()["result"]["tools"]
            assert [t["name"] for t in tools] == ["wiki_v2_space_getNode"]

            # Disallowed write tool rejected even if invoked directly
            blocked_resp = await hc.post(
                "/mcp",
                headers={"Accept": "application/json, text/event-stream"},
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "drive_v1_permissionMember_create", "arguments": {}},
                },
            )
            assert blocked_resp.status_code == 200
            assert blocked_resp.json()["result"].get("isError") is True

