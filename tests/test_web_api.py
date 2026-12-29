import json
from types import SimpleNamespace

import httpx
import pytest

from lumina.agent.group_config import GroupConfig
from lumina.agent.knowledge import KnowledgeBase
from lumina.agent.permissions import PermissionStore
from lumina.agent.persona import PersonaStore
from lumina.agent.plugins import PluginManager
from lumina.agent.skills import SkillStore
from lumina.agent.stats import StatsStore
from lumina.config import Settings
from lumina.tools.registry import ToolRegistry
from lumina.web import AUTH_TOKENS, LOG_BUFFER, app, state


class FakeAgent:
    async def handle_message(self, event, *, level_override=None, scope_override=None):
        return f"echo:{scope_override or event.user_id}:{level_override or 'none'}:{event.raw_message}"


@pytest.fixture
def web_env(tmp_path):
    old_attrs = state.__dict__.copy()
    AUTH_TOKENS.clear()
    LOG_BUFFER.clear()
    LOG_BUFFER.append("2026-12-02 12:00:00 INFO lumina started")

    providers_file = tmp_path / "providers.yaml"
    providers_file.write_text("providers: []\n", encoding="utf-8")
    mcp_file = tmp_path / "mcp_servers.yaml"
    mcp_file.write_text("servers: []\n", encoding="utf-8")

    state.bot_id = 123456
    state.settings = Settings(
        deepseek_api_key="sk-test",
        admin_password="secret",
        providers_config=str(providers_file),
        mcp_config=str(mcp_file),
        db_path=str(tmp_path / "lumina.db"),
        _env_file=None,
    )
    state.registry = ToolRegistry([], allow_risky=set())
    state.provider = SimpleNamespace(default="deepseek")
    state.scheduler = SimpleNamespace(list_jobs=lambda: [])
    state.kb = KnowledgeBase(str(tmp_path / "kb.db"))
    state.agent = FakeAgent()
    state.memory = None
    state.allowlist = set()
    state.allowlist_path = tmp_path / "allowlist.json"
    state.providers_path = providers_file
    state.persona = PersonaStore(str(tmp_path / "personas.json"))
    state.permission = PermissionStore(str(tmp_path / "permissions.json"))
    state.skill = SkillStore(str(tmp_path / "skills.json"))
    state.plugins = SimpleNamespace(list_plugins=lambda: [])
    state.mcp_clients = []
    state.mcp_config_path = mcp_file
    state.task = None
    state.meme = None
    state.group_config = GroupConfig(str(tmp_path / "group_config.json"))
    state.stats = StatsStore(str(tmp_path / "stats.json"))
    state.stats.bump("messages")
    state.data_dir = tmp_path

    yield tmp_path

    state.__dict__.clear()
    state.__dict__.update(old_attrs)
    AUTH_TOKENS.clear()


@pytest.mark.asyncio
async def test_web_api_flow(web_env):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Unauthenticated rejected
        r = await client.get("/api/status")
        assert r.status_code == 401

        # Wrong password rejected
        r = await client.post("/api/login", json={"password": "bad"})
        assert r.status_code == 401

        # Login ok
        r = await client.post("/api/login", json={"password": "secret"})
        assert r.status_code == 200
        headers = {"Authorization": f"Bearer {r.json()['token']}"}

        # Status includes stats and counts
        r = await client.get("/api/status", headers=headers)
        assert r.status_code == 200
        data = r.json()
        assert data["bot_id"] == 123456
        assert data["stats_today"]["messages"] == 1
        assert "counts" in data

        # Providers CRUD + preserve api_key on blank update + set default
        r = await client.post(
            "/api/providers",
            headers=headers,
            json={
                "id": "p1",
                "base_url": "https://api.example.com",
                "api_key": "sk-keep-me",
                "model": "m1",
                "type": "chat",
            },
        )
        assert r.status_code == 200
        r = await client.put(
            "/api/providers/p1",
            headers=headers,
            json={"base_url": "https://api.example.com/v1", "api_key": "", "model": "m2", "type": "chat"},
        )
        assert r.status_code == 200
        r = await client.get("/api/providers", headers=headers)
        p1 = r.json()["providers"][0]
        assert p1["model"] == "m2"
        assert p1["has_api_key"] is True

        r = await client.post("/api/providers/default", headers=headers, json={"default_provider": "p1"})
        assert r.status_code == 200
        assert r.json()["default"] == "p1"

        # Personas create + bind + unbind
        r = await client.post("/api/personas", headers=headers, json={"name": "测试人设", "prompt": "hi"})
        pid = r.json()["id"]
        r = await client.post("/api/personas/bind", headers=headers, json={"id": pid, "scope": "group", "target": "999"})
        assert r.json()["bound"] is True
        r = await client.post("/api/personas/unbind", headers=headers, json={"scope": "group", "target": "999"})
        assert r.json()["unbound"] is True

        # Skills create + update
        r = await client.post("/api/skills", headers=headers, json={"name": "查天气", "trigger": "天气", "prompt": "search"})
        sid = r.json()["id"]
        r = await client.put(f"/api/skills/{sid}", headers=headers, json={"name": "查天气v2", "trigger": "天气,气温"})
        assert r.json()["updated"] is True

        # Permissions grant + revoke + ACL policies
        await client.post("/api/permissions", headers=headers, json={"user_id": "10086", "level": "vip"})
        r = await client.get("/api/permissions", headers=headers)
        assert "10086" in r.json()["permissions"]["vip"]
        assert len(r.json()["audit_log"]) >= 1
        await client.post("/api/permissions/revoke", headers=headers, json={"user_id": "10086"})
        r = await client.get("/api/permissions", headers=headers)
        assert "10086" not in r.json()["permissions"]["vip"]

        r = await client.post(
            "/api/permissions/group-policy",
            headers=headers,
            json={"group_id": "777", "disabled_tools": ["set_group_name"], "allowed_risky": ["set_qq_avatar"]},
        )
        assert r.status_code == 200
        assert r.json()["policy"]["disabled_tools"] == ["set_group_name"]

        r = await client.post(
            "/api/permissions/user-policy",
            headers=headers,
            json={"user_id": "555", "allowed_tools": ["set_qq_avatar"], "denied_tools": ["web_search"]},
        )
        assert r.status_code == 200
        assert r.json()["policy"]["allowed_tools"] == ["set_qq_avatar"]

        # KB add + update + search + namespace filter
        r = await client.post("/api/kb", headers=headers, json={"namespace": "ns1", "text": "hello old"})
        doc_id = r.json()["id"]
        r = await client.put(f"/api/kb/{doc_id}", headers=headers, json={"namespace": "ns1", "text": "hello lumina"})
        assert r.json()["updated"] is True
        await client.post("/api/kb", headers=headers, json={"namespace": "ns2", "text": "other doc"})
        r = await client.get("/api/kb", headers=headers, params={"namespace": "ns1", "q": "lumina"})
        assert len(r.json()["docs"]) == 1
        assert r.json()["docs"][0]["text"] == "hello lumina"

        # Groups policy CRUD
        r = await client.put("/api/groups/888", headers=headers, json={"reply_mode": "invalid"})
        assert r.status_code == 400
        r = await client.put("/api/groups/888", headers=headers, json={"reply_mode": "all"})
        assert r.status_code == 200
        r = await client.get("/api/groups", headers=headers)
        assert r.json()["groups"]["888"]["reply_mode"] == "all"
        await client.delete("/api/groups/888", headers=headers)
        r = await client.get("/api/groups", headers=headers)
        assert "888" not in r.json()["groups"]

        # Config read & persisted update
        r = await client.get("/api/config", headers=headers)
        assert r.status_code == 200
        assert r.json()["secrets"]["has_deepseek_key"] is True
        r = await client.put("/api/config", headers=headers, json={"max_steps": 16})
        assert r.status_code == 200
        assert r.json()["persisted"] is True
        assert state.settings.max_steps == 16
        assert json.loads((web_env / "runtime_config.json").read_text(encoding="utf-8"))["max_steps"] == 16

        # Chat + SSE stream (isolated web scope & developer level)
        r = await client.post("/api/chat", headers=headers, json={"message": "hi", "session_id": 42})
        assert r.status_code == 200
        assert r.json()["reply"] == "echo:web:42:developer:hi"
        assert r.json()["scope"] == "web:42"

        r = await client.post("/api/chat/stream", headers=headers, json={"message": "stream", "session_id": 7})
        assert r.status_code == 200
        events = [
            json.loads(line.removeprefix("data: "))
            for line in r.text.splitlines()
            if line.startswith("data: ")
        ]
        assert events[-1]["type"] == "done"
        assert events[-1]["reply"] == "echo:web:7:developer:stream"

        # Logs clear
        r = await client.get("/api/logs", headers=headers)
        assert len(r.json()["logs"]) == 1
        await client.delete("/api/logs", headers=headers)
        r = await client.get("/api/logs", headers=headers)
        assert r.json()["logs"] == []


@pytest.mark.asyncio
async def test_group_workspace_api(web_env):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post("/api/login", json={"password": "secret"})
        headers = {"Authorization": f"Bearer {r.json()['token']}"}

        # Invalid style_mode rejected
        bad = await client.put(
            "/api/groups/1139553374",
            headers=headers,
            json={"reply_mode": "mention_only", "style_mode": "invalid_style"},
        )
        assert bad.status_code == 400

        # Full WorkspaceProfile save
        payload = {
            "enabled": True,
            "reply_mode": "mention_only",
            "style_mode": "assistant",
            "provider_id": "antigravity",
            "fallback_providers": ["glm"],
            "enabled_mcp_servers": ["lark", "mineru"],
            "enabled_skills": ["taojin-manual-lookup"],
            "kb_namespaces": ["group:1139553374"],
        }
        r = await client.put("/api/groups/1139553374", headers=headers, json=payload)
        assert r.status_code == 200
        saved = r.json()
        assert saved["style_mode"] == "assistant"
        assert saved["provider_id"] == "antigravity"
        assert saved["fallback_providers"] == ["glm"]
        assert saved["enabled_mcp_servers"] == ["lark", "mineru"]
        assert saved["enabled_skills"] == ["taojin-manual-lookup"]
        assert saved["inject_memes"] is False

        # Partial update preserves other workspace fields
        r2 = await client.put("/api/groups/1139553374", headers=headers, json={"reply_mode": "all"})
        assert r2.status_code == 200
        r_list = await client.get("/api/groups", headers=headers)
        g = r_list.json()["groups"]["1139553374"]
        assert g["reply_mode"] == "all"
        assert g["style_mode"] == "assistant"
        assert g["provider_id"] == "antigravity"
        assert g["enabled_mcp_servers"] == ["lark", "mineru"]


@pytest.mark.asyncio
async def test_mcp_hot_reload_purges_tools_and_preserves_env_placeholders(web_env, monkeypatch):
    monkeypatch.setenv("TEST_MINERU_SECRET", "plain-secret-never-write-to-disk")
    state.mcp_config_path.write_text(
        "servers:\n"
        "  - name: mineru\n"
        "    command: uvx\n"
        "    args: [mineru-mcp]\n"
        "    env:\n"
        "      MINERU_API_KEY: ${TEST_MINERU_SECRET}\n",
        encoding="utf-8",
    )

    async def fake_start(self):
        self.session = object()

    async def fake_close(self):
        self.session = None

    async def fake_list_tools(self):
        return [
            SimpleNamespace(
                name="wiki_v2_space_getNode",
                description="获取飞书知识库节点",
                inputSchema={"properties": {"token": {"type": "string"}}, "required": ["token"]},
            )
        ]

    monkeypatch.setattr("lumina.mcp_client.McpClient.start", fake_start)
    monkeypatch.setattr("lumina.mcp_client.McpClient.close", fake_close)
    monkeypatch.setattr("lumina.mcp_client.McpClient.list_tools", fake_list_tools)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post("/api/login", json={"password": "secret"})
        headers = {"Authorization": f"Bearer {r.json()['token']}"}

        # Add HTTP MCP server with group scoping
        add_res = await client.post(
            "/api/mcp",
            headers=headers,
            json={
                "name": "lark",
                "transport": "streamable_http",
                "url": "http://host.docker.internal:8790/mcp",
                "groups": ["1139553374"],
                "risk": "safe",
            },
        )
        assert add_res.status_code == 200
        assert add_res.json().get("ok") is True

        # Raw ${ENV} placeholder preserved on disk!
        disk_text = state.mcp_config_path.read_text(encoding="utf-8")
        assert "${TEST_MINERU_SECRET}" in disk_text
        assert "plain-secret-never-write-to-disk" not in disk_text

        def _all_tool_names(resp_json: dict) -> set[str]:
            names = set()
            for items in (resp_json.get("categories") or {}).values():
                for item in items:
                    names.add(item["name"])
            return names

        t_res = await client.get("/api/tools", headers=headers)
        assert "mcp_lark_wiki_v2_space_getNode" in _all_tool_names(t_res.json())

        # Stop purges tools from registry
        stop_res = await client.post("/api/mcp/lark/stop", headers=headers)
        assert stop_res.status_code == 200
        t_after_stop = await client.get("/api/tools", headers=headers)
        assert "mcp_lark_wiki_v2_space_getNode" not in _all_tool_names(t_after_stop.json())

        # Start re-registers tools with group scope
        start_res = await client.post("/api/mcp/lark/start", headers=headers)
        assert start_res.status_code == 200
        t_after_start = await client.get("/api/tools", headers=headers)
        assert "mcp_lark_wiki_v2_space_getNode" in _all_tool_names(t_after_start.json())
        assert (
            state.registry.get(
                "mcp_lark_wiki_v2_space_getNode", context={"group_id": "715440651"}
            )
            is None
        )
        tool_obj = state.registry.get(
            "mcp_lark_wiki_v2_space_getNode", context={"group_id": "1139553374"}
        )
        assert tool_obj is not None
        assert tool_obj.allowed_groups == {"1139553374"}

        # Delete stops & purges tools AND preserves ${ENV} on disk
        del_res = await client.delete("/api/mcp/lark", headers=headers)
        assert del_res.status_code == 200
        t_after_del = await client.get("/api/tools", headers=headers)
        assert "mcp_lark_wiki_v2_space_getNode" not in _all_tool_names(t_after_del.json())
        disk_after_del = state.mcp_config_path.read_text(encoding="utf-8")
        assert "${TEST_MINERU_SECRET}" in disk_after_del
        assert "plain-secret-never-write-to-disk" not in disk_after_del


@pytest.mark.asyncio
async def test_config_empty_reset_and_password_token_invalidation(web_env):
    state.settings.tavily_api_key = "tvly-existing-key"
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post("/api/login", json={"password": "secret"})
        old_headers = {"Authorization": f"Bearer {r.json()['token']}"}

        # Empty string resets tavily_api_key
        r_clear = await client.put("/api/config", headers=old_headers, json={"tavily_api_key": ""})
        assert r_clear.status_code == 200
        assert state.settings.tavily_api_key == ""
        r_cfg = await client.get("/api/config", headers=old_headers)
        assert r_cfg.json()["secrets"]["has_tavily_key"] is False

        # Changing admin_password invalidates existing tokens
        r_pw = await client.put("/api/config", headers=old_headers, json={"admin_password": "new-password-2"})
        assert r_pw.status_code == 200
        r_old = await client.get("/api/status", headers=old_headers)
        assert r_old.status_code == 401

        r_new_login = await client.post("/api/login", json={"password": "new-password-2"})
        assert r_new_login.status_code == 200
        new_headers = {"Authorization": f"Bearer {r_new_login.json()['token']}"}
        assert (await client.get("/api/status", headers=new_headers)).status_code == 200


@pytest.mark.asyncio
async def test_kb_delete_uses_delete_any_and_skills_reload_api(web_env, monkeypatch):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post("/api/login", json={"password": "secret"})
        headers = {"Authorization": f"Bearer {r.json()['token']}"}

        added = await client.post("/api/kb", headers=headers, json={"namespace": "ns_del", "text": "飞书手册条目"})
        doc_id = added.json()["id"]

        called_ids = []
        orig_delete_any = state.kb.delete_any

        async def spy_delete_any(did: int):
            called_ids.append(did)
            return await orig_delete_any(did)

        monkeypatch.setattr(state.kb, "delete_any", spy_delete_any)
        del_r = await client.delete(f"/api/kb/{doc_id}", headers=headers)
        assert del_r.status_code == 200
        assert del_r.json() == {"deleted": True, "id": doc_id}
        assert called_ids == [doc_id]

        # SKILL.md reload endpoint
        skill_dir = web_env / "skills" / "taojin-manual-lookup"
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: taojin-manual-lookup\ndescription: 淘金出海飞书知识库查询\ngroups: ['1139553374']\n---\n查询步骤",
            encoding="utf-8",
        )
        state.skill.skill_dirs = [web_env / "skills"]
        reload_r = await client.post("/api/skills/reload", headers=headers)
        assert reload_r.status_code == 200
        assert reload_r.json()["loaded"] == 1

        skills_r = await client.get("/api/skills", headers=headers)
        md_items = [s for s in skills_r.json()["skills"] if s.get("kind") == "skill_md"]
        assert len(md_items) == 1
        assert md_items[0]["name"] == "taojin-manual-lookup"

