import json
from types import SimpleNamespace

import httpx
import pytest

from lumina.agent.group_config import GroupConfig
from lumina.agent.knowledge import KnowledgeBase
from lumina.agent.permissions import PermissionStore
from lumina.agent.persona import PersonaStore
from lumina.agent.plugins import PluginManager
from lumina.agent.rvc_svc import RvcSvcManager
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
    state.rvc = RvcSvcManager(tmp_path)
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
async def test_rvc_svc_web_and_plugin(web_env, monkeypatch, tmp_path):
    # Verify plugin loads and registers tools cleanly
    pm = PluginManager(["/Users/a4869/project/ai-bot/lumina/plugins"])
    pm.load(state.registry, context={"rvc_svc": state.rvc, "data_dir": str(tmp_path)})
    tool_names = {t.name for t in state.registry.all_tools()}
    assert {"search_song", "list_rvc_svc_models", "sing_cover_song"} <= tool_names

    # Mock Gradio prediction & NetEase search for deterministic testing
    fake_wav = tmp_path / "sample.wav"
    fake_wav.write_bytes(b"RIFFdemo")

    async def fake_predict(base_url, *args, timeout=300, **kwargs):
        if kwargs.get("api_name") == "/show_model":
            return ["whale_v1.pth", "demo_v2.pth"]
        if kwargs.get("api_name") == "/convert":
            return str(fake_wav)
        raise AssertionError(f"unexpected api_name: {kwargs}")

    async def fake_search(keyword, limit=10):
        return [{"id": 1901371647, "name": keyword, "artists": "Eason", "duration": 256000}]

    monkeypatch.setattr(state.rvc, "_predict", fake_predict)
    monkeypatch.setattr(state.rvc, "search_songs", fake_search)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post("/api/login", json={"password": "secret"})
        token = r.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Config update
        r = await client.put(
            "/api/rvc/config",
            headers=headers,
            json={"rvc_base_url": "http://127.0.0.1:7860", "inference_timeout": 180},
        )
        assert r.status_code == 200
        assert r.json()["rvc_base_url"] == "http://127.0.0.1:7860/"

        # Health check
        r = await client.get("/api/rvc/health", headers=headers)
        assert r.status_code == 200
        assert "rvc" in r.json() and "svc" in r.json()

        # Search songs
        r = await client.get("/api/rvc/search", headers=headers, params={"keyword": "孤勇者"})
        assert r.status_code == 200
        assert r.json()["songs"][0]["id"] == 1901371647

        # Refresh models
        r = await client.post("/api/rvc/models/refresh", headers=headers, json={"api_type": "rvc"})
        assert r.status_code == 200
        assert [m["name"] for m in r.json()["models"]] == ["whale_v1.pth", "demo_v2.pth"]

        # Start cover task and wait briefly for background coroutine
        r = await client.post(
            "/api/rvc/cover",
            headers=headers,
            json={
                "song_id": 1901371647,
                "song_name": "孤勇者",
                "model_name": "whale_v1.pth",
                "api_type": "rvc",
                "key_shift": 2,
            },
        )
        assert r.status_code == 200
        task_id = r.json()["task"]["id"]

        import asyncio
        await asyncio.sleep(0.1)

        r = await client.get("/api/rvc/tasks", headers=headers)
        tasks = r.json()["tasks"]
        assert tasks[0]["id"] == task_id
        assert tasks[0]["status"] == "done"
        audio_file = tasks[0]["audio_file"]

        # Audio download via query token (used by <audio> element)
        r = await client.get(f"/api/rvc/audio/{audio_file}", params={"token": token})
        assert r.status_code == 200
        assert r.content == b"RIFFdemo"

        # Delete task cleans up file
        r = await client.delete(f"/api/rvc/tasks/{task_id}", headers=headers)
        assert r.status_code == 200
        assert not (state.rvc.output_dir / audio_file).exists()
