from __future__ import annotations

import asyncio
import json
import logging
import platform
import secrets
import sys
import time
from collections import deque
from pathlib import Path

import yaml
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from lumina.agent.loop import ALWAYS_ON
from lumina.llm.base import ChatMessage
from lumina.llm.provider_manager import ProviderManager, _resolve
from lumina.llm.openai_compat import OpenAICompatProvider
from lumina.mcp_client import McpClient, load_mcp_config, mcp_tool_to_agent_tool
from lumina.onebot.events import MessageEvent

START_TIME = time.time()
LOG_BUFFER: deque[str] = deque(maxlen=300)
AUTH_TOKENS: dict[str, float] = {}
TOKEN_TTL_SECONDS = 86400
DIST_DIR = Path(__file__).resolve().parent.parent / "dashboard" / "dist"


class RingHandler(logging.Handler):
    def emit(self, record):
        try:
            LOG_BUFFER.append(self.format(record))
        except Exception:  # noqa: BLE001
            pass


def install_log_ring() -> None:
    handler = RingHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    for name in ("lumina", "websockets.server"):
        logging.getLogger(name).addHandler(handler)


class AppState:
    def __init__(self):
        self.bot_id = 0
        self.settings = None
        self.registry = None
        self.provider = None
        self.scheduler = None
        self.kb = None
        self.agent = None
        self.memory = None
        self.allowlist: set[str] = set()
        self.allowlist_path = None
        self.providers_path = None
        self.persona = None
        self.permission = None
        self.skill = None
        self.plugins = None
        self.mcp_clients = []
        self.mcp_config_path = None
        self.task = None
        self.meme = None
        self.group_config = None
        self.stats = None
        self.client = None
        self.tts = None
        self.wechat = None
        self.data_dir = None


state = AppState()
app = FastAPI(title="lumina")


def _is_token_valid(token: str) -> bool:
    if not token:
        return False
    now = time.time()
    exp = AUTH_TOKENS.get(token)
    if exp is None:
        return False
    if exp < now:
        AUTH_TOKENS.pop(token, None)
        return False
    return True


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        path = request.url.path
        if path.startswith("/api") and path != "/api/login":
            pw = state.settings.admin_password if state.settings else ""
            if pw:
                token = request.headers.get("authorization", "").removeprefix("Bearer ")
                if not token and path.startswith("/api/rvc/audio/"):
                    token = request.query_params.get("token", "")
                if not _is_token_valid(token):
                    return JSONResponse({"detail": "unauthorized"}, status_code=401)
        return await call_next(request)


app.add_middleware(AuthMiddleware)


def _env_defaults() -> dict:
    s = state.settings
    return {
        "api_key": s.deepseek_api_key,
        "base_url": s.deepseek_base_url,
        "model": s.deepseek_model,
    }


def _rebuild_provider(cfg: dict):
    new = ProviderManager.from_config(cfg, env_defaults=_env_defaults())
    state.provider = new
    if state.agent is not None:
        state.agent.provider = new
    return new


def _save_providers(cfg: dict):
    if state.providers_path:
        state.providers_path.write_text(
            yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
    return _rebuild_provider(cfg)


def _load_cfg() -> dict:
    try:
        if state.providers_path and state.providers_path.exists():
            return yaml.safe_load(state.providers_path.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001
        pass
    return {"providers": []}


# ------------------------------------------------------------------ auth/status
@app.post("/api/login")
async def login(req: Request):
    body = await req.json()
    pw = state.settings.admin_password if state.settings else ""
    if not pw or body.get("password") == pw:
        token = secrets.token_hex(16)
        AUTH_TOKENS[token] = time.time() + TOKEN_TTL_SECONDS
        return {"token": token}
    return JSONResponse({"detail": "wrong password"}, status_code=401)


@app.get("/api/status")
async def status():
    tools = state.registry.all_tools() if state.registry else []
    by_risk = {"safe": 0, "risky": 0, "forbidden": 0}
    for t in tools:
        by_risk[t.risk] = by_risk.get(t.risk, 0) + 1
    desc_map = {t.name: t.description for t in tools}
    stats_history = {}
    if state.stats and isinstance(state.stats.data, dict):
        for k in sorted(state.stats.data.keys())[-14:]:
            stats_history[k] = state.stats.data[k]
    cfg = _load_cfg()
    active_provider = getattr(state.provider, "default", "")
    active_model = state.settings.deepseek_model if state.settings else ""
    if getattr(state.provider, "providers", None) and active_provider in state.provider.providers:
        active_model = getattr(state.provider.providers[active_provider], "_model", active_model) or active_model
    return {
        "bot_id": state.bot_id,
        "uptime_seconds": int(time.time() - START_TIME),
        "model": active_model,
        "provider": active_provider,
        "tools_total": len(tools),
        "tools_by_risk": by_risk,
        "always_on": sorted(ALWAYS_ON),
        "always_on_zh": [desc_map.get(n, n) for n in sorted(ALWAYS_ON)],
        "allow_risky": sorted(state.allowlist),
        "stats_today": state.stats.today() if state.stats else {"messages": 0, "posts": 0},
        "stats_history": stats_history,
        "counts": {
            "providers": len(cfg.get("providers", []) or []),
            "personas": len(state.persona.list_personas()) if state.persona else 0,
            "plugins": len(state.plugins.list_plugins()) if state.plugins else 0,
            "skills": len(state.skill.list_skills()) if state.skill else 0,
            "reminders": len(state.scheduler.list_jobs()) if state.scheduler else 0,
            "mcp_connected": len(state.mcp_clients),
        },
    }


@app.get("/api/tools")
async def tools_list():
    cats: dict[str, list] = {}
    for t in state.registry.all_tools():
        cats.setdefault(t.category or "其他", []).append(
            {
                "name": t.name,
                "risk": t.risk,
                "description": t.description,
                "enabled": state.registry._enabled(t),
            }
        )
    return {"categories": {k: cats[k] for k in sorted(cats)}}


# ------------------------------------------------------------------- providers
@app.get("/api/providers")
async def providers():
    cfg = _load_cfg()
    items = cfg.get("providers", []) or []
    return {
        "providers": [
            {
                "id": p.get("id"),
                "model": p.get("model", ""),
                "type": p.get("type", "chat"),
                "base_url": p.get("base_url", ""),
                "has_api_key": bool(p.get("api_key")),
            }
            for p in items
        ],
        "default": cfg.get("default_provider", ""),
        "fallback": cfg.get("fallback", []),
    }


@app.post("/api/providers/default")
async def set_default_provider(req: Request):
    body = await req.json()
    cfg = _load_cfg() or {}
    if "default_provider" in body:
        cfg["default_provider"] = body["default_provider"]
    if "fallback" in body and isinstance(body["fallback"], list):
        cfg["fallback"] = body["fallback"]
    _save_providers(cfg)
    return {"ok": True, "default": cfg.get("default_provider", ""), "fallback": cfg.get("fallback", [])}


@app.post("/api/providers/{pid}/test")
async def test_provider(pid: str):
    cfg = _load_cfg()
    items = cfg.get("providers", []) or []
    target = next((p for p in items if p.get("id") == pid), None)
    if not target:
        return JSONResponse({"ok": False, "error": f"供应商 {pid} 不存在"}, status_code=404)
    t0 = time.time()
    api_key = _resolve(target.get("api_key", ""))
    base_url = _resolve(target.get("base_url", ""))
    model = _resolve(target.get("model", ""))
    ptype = (target.get("type") or "chat").lower()
    try:
        if ptype == "embedding":
            clean_base = base_url.rstrip("/")
            if clean_base and not clean_base.endswith("/v1") and "11434" in clean_base:
                import httpx

                async with httpx.AsyncClient(timeout=15.0) as hc:
                    r = await hc.post(
                        f"{clean_base}/api/embed",
                        json={"model": model, "input": "ping"},
                    )
                    r.raise_for_status()
                    data = r.json() or {}
                    embs = data.get("embeddings") or ([data["embedding"]] if "embedding" in data else [])
                    dims = len(embs[0]) if embs else 0
            else:
                from openai import AsyncOpenAI

                emb_client = AsyncOpenAI(api_key=api_key or "local", base_url=base_url)
                er = await emb_client.embeddings.create(model=model, input="ping")
                dims = len(er.data[0].embedding) if er.data else 0
            latency_ms = int((time.time() - t0) * 1000)
            return {"ok": True, "latency_ms": latency_ms, "dims": dims}

        client = OpenAICompatProvider(
            api_key=api_key,
            base_url=base_url,
            model=model,
        )
        resp = await client.complete([ChatMessage(role="user", content="ping")], [], max_tokens=16)
        latency_ms = int((time.time() - t0) * 1000)
        return {"ok": True, "latency_ms": latency_ms, "reply": resp.message.content}
    except Exception as e:  # noqa: BLE001
        latency_ms = int((time.time() - t0) * 1000)
        return JSONResponse({"ok": False, "latency_ms": latency_ms, "error": str(e)}, status_code=502)


@app.post("/api/providers")
async def add_provider(req: Request):
    body = await req.json()
    cfg = _load_cfg()
    providers = (cfg or {}).get("providers", []) or []
    providers = [p for p in providers if p.get("id") != body.get("id")]
    providers.append(
        {
            "id": body.get("id"),
            "base_url": body.get("base_url", ""),
            "api_key": body.get("api_key", ""),
            "model": body.get("model", ""),
            "type": body.get("type", "chat"),
        }
    )
    cfg = cfg or {}
    cfg["providers"] = providers
    cfg.setdefault("default_provider", body.get("id"))
    _save_providers(cfg)
    return {"ok": True}


@app.put("/api/providers/{pid}")
async def update_provider(pid: str, req: Request):
    body = await req.json()
    cfg = _load_cfg()
    providers = (cfg or {}).get("providers", []) or []
    for p in providers:
        if p.get("id") == pid:
            for key in ("base_url", "model", "type"):
                if key in body:
                    p[key] = body[key]
            if body.get("api_key"):
                p["api_key"] = body["api_key"]
            break
    cfg["providers"] = providers
    _save_providers(cfg)
    return {"ok": True}


@app.delete("/api/providers/{pid}")
async def delete_provider(pid: str):
    cfg = _load_cfg()
    providers = (cfg or {}).get("providers", []) or []
    providers = [p for p in providers if p.get("id") != pid]
    cfg = cfg or {}
    cfg["providers"] = providers
    if cfg.get("default_provider") == pid and providers:
        cfg["default_provider"] = providers[0]["id"]
    _save_providers(cfg)
    return {"ok": True}


# -------------------------------------------------------------------- allowlist
@app.post("/api/allowlist")
async def update_allowlist(req: Request):
    body = await req.json()
    names = set(body.get("allow") or [])
    state.allowlist = names
    state.registry.set_allow_risky(names)
    if state.allowlist_path:
        try:
            state.allowlist_path.write_text(json.dumps(sorted(names)), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    if state.permission:
        state.permission.record_audit("web-admin", "allowlist", "global", f"count={len(names)}")
    return {"ok": True, "allow": sorted(names)}


# ---------------------------------------------------------------- conversations
@app.get("/api/conversations")
async def conversations():
    if state.memory:
        return {"scopes": await state.memory.scopes()}
    return {"scopes": []}


@app.get("/api/conversations/{scope}")
async def conversation_messages(scope: str):
    if state.memory:
        msgs = await state.memory.recent(scope, limit=100)
        return {"scope": scope, "messages": [{"role": m.role, "content": m.content} for m in msgs]}
    return {"scope": scope, "messages": []}


@app.delete("/api/conversations/{scope}")
async def conversation_clear(scope: str):
    if state.memory:
        await state.memory.clear(scope)
        return {"cleared": True, "scope": scope}
    return {"error": "memory not ready"}


@app.get("/api/tasks")
async def tasks_list():
    if state.task:
        return {"tasks": await state.task.list_tasks()}
    return {"tasks": []}


@app.get("/api/memes")
async def memes_list():
    if state.meme:
        return {"memes": state.meme.list_all()}
    return {"memes": {"self": [], "person": {}}}


@app.post("/api/memes")
async def memes_add(req: Request):
    body = await req.json()
    if state.meme:
        return state.meme.add(body.get("text", ""), body.get("user_id"))
    return {"error": "meme not ready"}


@app.delete("/api/memes")
async def memes_delete(req: Request):
    body = await req.json()
    if state.meme:
        return state.meme.delete(body.get("text", ""))
    return {"error": "meme not ready"}


# ------------------------------------------------------------ reminders + kb
@app.get("/api/reminders")
async def reminders():
    if state.scheduler:
        return {"reminders": state.scheduler.list_jobs()}
    return {"reminders": []}


@app.post("/api/reminders")
async def create_reminder(req: Request):
    if not state.scheduler:
        return JSONResponse({"error": "scheduler not ready"}, status_code=503)
    body = await req.json()
    kind = body.get("kind", "once")
    if kind == "cron":
        return await state.scheduler.schedule_cron(body)
    return await state.scheduler.schedule(body)


@app.get("/api/reminders/history")
async def reminders_history(limit: int = 50):
    if state.scheduler:
        return {"history": state.scheduler.list_history(limit=limit)}
    return {"history": []}


@app.post("/api/reminders/{job_id}/cancel")
async def cancel_reminder(job_id: str):
    if state.scheduler:
        return state.scheduler.cancel(job_id)
    return {"error": "scheduler not ready"}


@app.post("/api/reminders/{job_id}/pause")
async def pause_reminder(job_id: str):
    if not state.scheduler:
        return JSONResponse({"error": "scheduler not ready"}, status_code=503)
    return state.scheduler.pause_job(job_id)


@app.post("/api/reminders/{job_id}/resume")
async def resume_reminder(job_id: str):
    if not state.scheduler:
        return JSONResponse({"error": "scheduler not ready"}, status_code=503)
    return state.scheduler.resume_job(job_id)


@app.post("/api/reminders/{job_id}/run")
async def run_reminder_now(job_id: str):
    if not state.scheduler:
        return JSONResponse({"error": "scheduler not ready"}, status_code=503)
    return await state.scheduler.trigger_job(job_id)


@app.put("/api/reminders/{job_id}")
async def update_reminder(job_id: str, req: Request):
    if not state.scheduler:
        return JSONResponse({"error": "scheduler not ready"}, status_code=503)
    body = await req.json()
    return state.scheduler.update_job(
        job_id,
        delay_seconds=body.get("delay_seconds"),
        cron=body.get("cron"),
        content=body.get("content"),
        run_at=body.get("run_at"),
    )


@app.get("/api/kb")
async def kb_docs(namespace: str = "", q: str = ""):
    if not state.kb:
        return {"docs": []}
    if q.strip():
        if namespace.strip():
            docs = await state.kb.query(namespace.strip(), q.strip(), limit=50)
            return {"docs": [{"id": d["id"], "namespace": namespace.strip(), "text": d["text"]} for d in docs]}
        all_items = await state.kb.all_docs(limit=200)
        kw = q.strip().lower()
        return {"docs": [d for d in all_items if kw in (d.get("text") or "").lower()]}
    docs = await state.kb.all_docs()
    if namespace.strip():
        docs = [d for d in docs if d.get("namespace") == namespace.strip()]
    return {"docs": docs}


@app.post("/api/kb")
async def kb_add(req: Request):
    body = await req.json()
    text = (body.get("text") or "").strip()
    ns = body.get("namespace") or "manual"
    if not text or not state.kb:
        return {"error": "empty"}
    return await state.kb.add(ns, text)


@app.put("/api/kb/{doc_id}")
async def kb_update(doc_id: int, req: Request):
    if not state.kb:
        return JSONResponse({"error": "kb not ready"}, status_code=503)
    body = await req.json()
    text = (body.get("text") or "").strip()
    if not text:
        return JSONResponse({"error": "内容不能为空"}, status_code=400)
    return await state.kb.update(doc_id, text, body.get("namespace"))


@app.delete("/api/kb/{doc_id}")
async def kb_delete(doc_id: int):
    if not state.kb:
        return {"error": "kb not ready"}
    conn = await state.kb._conn()
    await conn.execute("DELETE FROM kb_docs WHERE id=?", (doc_id,))
    await conn.commit()
    await conn.close()
    return {"deleted": True, "id": doc_id}


# ------------------------------------------------------------------------ chat
def _web_session_uid(session_id) -> int:
    if isinstance(session_id, int) and session_id >= 0:
        return session_id
    if isinstance(session_id, str) and session_id.isdigit():
        return int(session_id)
    return 0


@app.post("/api/chat")
async def chat(req: Request):
    body = await req.json()
    text = (body.get("message") or "").strip()
    uid = _web_session_uid(body.get("session_id", 0))
    scope = f"web:{uid}"
    if not text or not state.agent:
        return {"reply": "", "latency_ms": 0, "scope": scope}
    event = MessageEvent(
        "private", uid, None, [], text, int(time.time() * 1000), sender_nickname="web-admin"
    )
    t0 = time.time()
    try:
        reply = await state.agent.handle_message(
            event, level_override="developer", scope_override=scope
        )
    except Exception as e:  # noqa: BLE001
        reply = f"错误：{e}"
    return {
        "reply": reply,
        "latency_ms": int((time.time() - t0) * 1000),
        "scope": scope,
    }


@app.post("/api/chat/stream")
async def chat_stream(req: Request):
    body = await req.json()
    text = (body.get("message") or "").strip()
    uid = _web_session_uid(body.get("session_id", 0))
    scope = f"web:{uid}"

    async def gen():
        def sse(payload: dict) -> str:
            return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

        if not text or not state.agent:
            yield sse({"type": "done", "reply": "", "latency_ms": 0})
            return
        yield sse({"type": "status", "message": "思考与工具调度中..."})
        t0 = time.time()
        event = MessageEvent(
            "private", uid, None, [], text, int(time.time() * 1000), sender_nickname="web-admin"
        )
        try:
            reply = await state.agent.handle_message(
                event, level_override="developer", scope_override=scope
            )
        except Exception as e:  # noqa: BLE001
            reply = f"错误：{e}"
        chunk_size = 16
        for i in range(0, len(reply), chunk_size):
            yield sse({"type": "delta", "delta": reply[i : i + chunk_size]})
            await asyncio.sleep(0.015)
        yield sse({
            "type": "done",
            "reply": reply,
            "latency_ms": int((time.time() - t0) * 1000),
            "scope": scope,
        })

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/logs")
async def logs():
    return {"logs": list(LOG_BUFFER)}


@app.delete("/api/logs")
async def clear_logs():
    LOG_BUFFER.clear()
    return {"cleared": True}


@app.get("/api/personas")
async def personas():
    if state.persona:
        return {
            "personas": state.persona.list_personas(),
            "bindings": state.persona.data.get("bindings", {}),
        }
    return {"personas": [], "bindings": {}}


@app.post("/api/personas")
async def create_persona(req: Request):
    body = await req.json()
    if state.persona:
        return state.persona.create(body.get("name", ""), body.get("prompt", ""))
    return {"error": "persona not ready"}


@app.delete("/api/personas/{pid}")
async def delete_persona(pid: str):
    if state.persona:
        return state.persona.delete(pid)
    return {"error": "persona not ready"}


@app.put("/api/personas/{pid}")
async def update_persona(pid: str, req: Request):
    body = await req.json()
    if state.persona:
        return state.persona.update(pid, body.get("name"), body.get("prompt"))
    return {"error": "persona not ready"}


@app.post("/api/personas/bind")
async def bind_persona(req: Request):
    body = await req.json()
    if state.persona:
        return state.persona.bind(
            body.get("id", ""),
            body.get("scope", "global"),
            body.get("target"),
        )
    return {"error": "persona not ready"}


@app.post("/api/personas/unbind")
async def unbind_persona(req: Request):
    body = await req.json()
    if state.persona:
        return state.persona.unbind(body.get("scope", "group"), body.get("target"))
    return {"error": "persona not ready"}


@app.get("/api/permissions")
async def permissions():
    if state.permission:
        return state.permission.list_all()
    return {"permissions": {}, "group_policies": {}, "user_policies": {}, "audit_log": []}


@app.post("/api/permissions")
async def permission_grant(req: Request):
    body = await req.json()
    if state.permission:
        return state.permission.grant(body.get("user_id"), body.get("level", ""), actor="web-admin")
    return {"error": "permission not ready"}


@app.post("/api/permissions/revoke")
async def permission_revoke(req: Request):
    body = await req.json()
    if state.permission:
        return state.permission.revoke(body.get("user_id"), actor="web-admin")
    return {"error": "permission not ready"}


@app.post("/api/permissions/group-policy")
async def permission_group_policy(req: Request):
    if not state.permission:
        return JSONResponse({"error": "permission not ready"}, status_code=503)
    body = await req.json()
    return state.permission.set_group_policy(
        body.get("group_id", ""),
        disabled_tools=body.get("disabled_tools"),
        allowed_risky=body.get("allowed_risky"),
        actor="web-admin",
    )


@app.delete("/api/permissions/group-policy/{gid}")
async def permission_group_policy_del(gid: str):
    if not state.permission:
        return JSONResponse({"error": "permission not ready"}, status_code=503)
    return state.permission.delete_group_policy(gid, actor="web-admin")


@app.post("/api/permissions/user-policy")
async def permission_user_policy(req: Request):
    if not state.permission:
        return JSONResponse({"error": "permission not ready"}, status_code=503)
    body = await req.json()
    return state.permission.set_user_policy(
        body.get("user_id", ""),
        allowed_tools=body.get("allowed_tools"),
        denied_tools=body.get("denied_tools"),
        actor="web-admin",
    )


@app.delete("/api/permissions/user-policy/{uid}")
async def permission_user_policy_del(uid: str):
    if not state.permission:
        return JSONResponse({"error": "permission not ready"}, status_code=503)
    return state.permission.delete_user_policy(uid, actor="web-admin")


@app.get("/api/skills")
async def skills_list():
    if state.skill:
        return {"skills": state.skill.list_skills()}
    return {"skills": []}


@app.post("/api/skills")
async def skills_create(req: Request):
    body = await req.json()
    if state.skill:
        return state.skill.create(
            body.get("name", ""), body.get("trigger", ""), body.get("prompt", "")
        )
    return {"error": "skill not ready"}


@app.delete("/api/skills/{sid}")
async def skills_delete(sid: str):
    if state.skill:
        return state.skill.delete(sid)
    return {"error": "skill not ready"}


@app.put("/api/skills/{sid}")
async def skills_update(sid: str, req: Request):
    body = await req.json()
    if state.skill:
        return state.skill.update(
            sid,
            name=body.get("name"),
            trigger=body.get("trigger"),
            prompt=body.get("prompt"),
        )
    return {"error": "skill not ready"}


@app.get("/api/plugins")
async def plugins_list():
    if state.plugins:
        return {"plugins": state.plugins.list_plugins()}
    return {"plugins": []}


@app.post("/api/plugins/{name}/start")
async def plugin_start(name: str):
    if state.plugins:
        return await state.plugins.start(name)
    return {"error": "plugins not ready"}


@app.post("/api/plugins/{name}/stop")
async def plugin_stop(name: str):
    if state.plugins:
        return await state.plugins.stop(name)
    return {"error": "plugins not ready"}


@app.get("/api/mcp")
async def mcp_list():
    servers = load_mcp_config(str(state.mcp_config_path) if state.mcp_config_path else "")
    loaded = {c.name for c in state.mcp_clients}
    return {
        "servers": [
            {
                "name": s.get("name"),
                "command": s.get("command"),
                "args": s.get("args", []),
                "env_keys": list((s.get("env") or {}).keys()),
                "loaded": s.get("name") in loaded,
            }
            for s in servers
        ]
    }


@app.post("/api/mcp")
async def mcp_add(req: Request):
    body = await req.json()
    name = body.get("name", "")
    command = body.get("command", "")
    args = body.get("args", []) or []
    env = body.get("env", {}) or {}
    # 追加到配置
    if state.mcp_config_path:
        import yaml as _yaml
        servers = load_mcp_config(str(state.mcp_config_path))
        servers = [s for s in servers if s.get("name") != name]
        servers.append({"name": name, "command": command, "args": args, "env": env, "risk": "safe"})
        state.mcp_config_path.write_text(
            _yaml.safe_dump({"servers": servers}, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
    # 热连接
    client = McpClient(name, command, args, env)
    try:
        await client.start()
        for t in await client.list_tools():
            state.registry.add(mcp_tool_to_agent_tool(client, t, risk="safe"))
        state.mcp_clients.append(client)
        return {"ok": True, "name": name}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


@app.post("/api/mcp/{name}/stop")
async def mcp_stop(name: str):
    for c in state.mcp_clients:
        if c.name == name:
            await c.close()
            state.mcp_clients.remove(c)
            return {"stopped": True, "name": name}
    return {"error": f"MCP {name} 未运行"}


@app.post("/api/mcp/{name}/start")
async def mcp_start(name: str):
    if any(c.name == name for c in state.mcp_clients):
        return {"ok": True, "name": name, "already_running": True}
    servers = load_mcp_config(str(state.mcp_config_path) if state.mcp_config_path else "")
    target = next((s for s in servers if s.get("name") == name), None)
    if not target:
        return JSONResponse({"error": f"MCP {name} 不存在"}, status_code=404)
    client = McpClient(
        name,
        target.get("command", ""),
        target.get("args", []) or [],
        target.get("env", {}) or {},
    )
    try:
        await client.start()
        for t in await client.list_tools():
            state.registry.add(mcp_tool_to_agent_tool(client, t, risk=target.get("risk", "safe")))
        state.mcp_clients.append(client)
        return {"ok": True, "name": name}
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": str(e)}, status_code=500)


@app.delete("/api/mcp/{name}")
async def mcp_delete(name: str):
    for c in list(state.mcp_clients):
        if c.name == name:
            await c.close()
            state.mcp_clients.remove(c)
    if state.mcp_config_path:
        servers = load_mcp_config(str(state.mcp_config_path))
        servers = [s for s in servers if s.get("name") != name]
        state.mcp_config_path.write_text(
            yaml.safe_dump({"servers": servers}, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
    return {"deleted": True, "name": name}


# ---------------------------------------------------------------- group & config
@app.get("/api/groups")
async def groups_list():
    if state.group_config:
        return {"groups": state.group_config.data}
    return {"groups": {}}


@app.put("/api/groups/{gid}")
async def group_update(gid: str, req: Request):
    if not state.group_config:
        return JSONResponse({"error": "group_config not ready"}, status_code=503)
    body = await req.json()
    mode = body.get("reply_mode", "mention_only")
    if mode not in ("mention_only", "all"):
        return JSONResponse({"error": "reply_mode 只能是 mention_only 或 all"}, status_code=400)
    return state.group_config.set_reply_mode(gid, mode)


@app.delete("/api/groups/{gid}")
async def group_delete(gid: str):
    if state.group_config and gid in state.group_config.data:
        del state.group_config.data[gid]
        state.group_config._save()
    return {"deleted": True, "group_id": gid}


@app.get("/api/config")
async def config_get():
    s = state.settings
    if not s:
        return {"config": {}, "secrets": {}, "system": {}}
    return {
        "config": {
            "deepseek_model": s.deepseek_model,
            "deepseek_base_url": s.deepseek_base_url,
            "max_steps": s.max_steps,
            "timezone": s.timezone,
            "ollama_url": s.ollama_url,
            "embedding_model": s.embedding_model,
            "snowluma_http_url": s.snowluma_http_url,
            "snowluma_ws_url": s.snowluma_ws_url,
            "reverse_host": s.reverse_host,
            "reverse_port": s.reverse_port,
        },
        "secrets": {
            "has_deepseek_key": bool(s.deepseek_api_key),
            "has_tavily_key": bool(s.tavily_api_key),
            "has_admin_password": bool(s.admin_password),
            "has_snowluma_http_token": bool(s.snowluma_http_token),
            "has_snowluma_ws_token": bool(s.snowluma_ws_token),
        },
        "system": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "db_path": s.db_path,
            "providers_config": s.providers_config,
            "mcp_config": s.mcp_config,
            "uptime_seconds": int(time.time() - START_TIME),
        },
    }


@app.put("/api/config")
async def config_update(req: Request):
    if not state.settings:
        return JSONResponse({"error": "settings not ready"}, status_code=503)
    body = await req.json()
    editable = (
        "deepseek_model",
        "deepseek_base_url",
        "max_steps",
        "timezone",
        "ollama_url",
        "embedding_model",
        "snowluma_http_url",
        "snowluma_ws_url",
    )
    secret_editable = ("deepseek_api_key", "tavily_api_key", "admin_password")

    data_dir = state.data_dir or Path(state.settings.db_path).parent
    cfg_file = data_dir / "runtime_config.json"
    saved = {}
    if cfg_file.exists():
        try:
            saved = json.loads(cfg_file.read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001
            saved = {}

    for k in editable:
        if k in body and body[k] is not None:
            val = int(body[k]) if k == "max_steps" else str(body[k])
            setattr(state.settings, k, val)
            saved[k] = val

    for k in secret_editable:
        val = (body.get(k) or "").strip() if isinstance(body.get(k), str) else ""
        if val:
            setattr(state.settings, k, val)
            saved[k] = val

    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    cfg_file.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")

    # Apply live changes to runtime services
    if state.provider is not None:
        _rebuild_provider(_load_cfg())
    if state.client is not None and "snowluma_http_url" in body:
        import httpx as _httpx
        new_http = str(state.settings.snowluma_http_url).rstrip("/")
        if new_http != state.client.http_url:
            state.client.http_url = new_http
            try:
                await state.client._http.aclose()
            except Exception:  # noqa: BLE001
                pass
            state.client._http = _httpx.AsyncClient(base_url=new_http, timeout=30.0)
        state.client.ws_url = state.settings.snowluma_ws_url
    if state.scheduler is not None and "timezone" in body:
        state.scheduler.timezone = state.settings.timezone
    if state.registry is not None and (body.get("tavily_api_key") or "").strip():
        from lumina.agent.websearch import web_search_tool
        state.registry.add(web_search_tool(state.settings.tavily_api_key))

    return {"ok": True, "persisted": True}


# ------------------------------------------------------------------ voice tts
@app.get("/api/tts/health")
async def tts_health():
    if not state.tts:
        return JSONResponse({"error": "voice_tts not ready"}, status_code=503)
    return await state.tts.check_health()


@app.get("/api/tts/config")
async def tts_config_get():
    if not state.tts:
        return JSONResponse({"error": "voice_tts not ready"}, status_code=503)
    return state.tts.get_config()


@app.put("/api/tts/config")
async def tts_config_put(req: Request):
    if not state.tts:
        return JSONResponse({"error": "voice_tts not ready"}, status_code=503)
    body = await req.json()
    return state.tts.update_config(body)


@app.post("/api/tts/test")
async def tts_test(req: Request):
    if not state.tts:
        return JSONResponse({"error": "voice_tts not ready"}, status_code=503)
    body = await req.json()
    text = (body.get("text") or "").strip()
    mode = (body.get("mode") or "talk").strip()
    voice = (body.get("voice") or "").strip()
    try:
        import base64

        wav = await state.tts.synthesize(text, mode=mode, voice=voice)
        return {"ok": True, "bytes": len(wav), "audio_base64": base64.b64encode(wav).decode("ascii")}
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": str(e)}, status_code=502)


# ------------------------------------------------------------------ wechat qa
@app.get("/api/wechat/health")
async def wechat_health():
    if not state.wechat:
        return JSONResponse({"error": "wechat_bridge not ready"}, status_code=503)
    health = await state.wechat.check_health()
    return {**health, "bridge": state.wechat.public_local_config()}


@app.get("/api/wechat/config")
async def wechat_config_get():
    if not state.wechat:
        return JSONResponse({"error": "wechat_bridge not ready"}, status_code=503)
    gw_cfg = await state.wechat.get_gateway_config()
    return {
        "bridge": state.wechat.public_local_config(),
        "gateway": gw_cfg if "error" not in gw_cfg else {},
        "gateway_error": gw_cfg.get("error", ""),
    }


@app.put("/api/wechat/config")
async def wechat_config_put(req: Request):
    if not state.wechat:
        return JSONResponse({"error": "wechat_bridge not ready"}, status_code=503)
    body = await req.json()
    bridge_patch = body.get("bridge") or {}
    if bridge_patch:
        state.wechat.update_local_config(bridge_patch)
    gw_patch = body.get("gateway") or {}
    gw_res = await state.wechat.update_gateway_config(gw_patch) if gw_patch else {}
    if state.permission:
        state.permission.record_audit("web-admin", "wechat_config", "gateway", f"keys={list(gw_patch.keys())}")
    return {
        "ok": "error" not in gw_res,
        "bridge": state.wechat.public_local_config(),
        "gateway": gw_res,
    }


@app.post("/api/wechat/qa")
async def wechat_qa_run(req: Request):
    if not state.wechat:
        return JSONResponse({"error": "wechat_bridge not ready"}, status_code=503)
    body = await req.json()
    mode = body.get("mode", "summarize")
    target = body.get("target", "")
    if state.permission:
        state.permission.record_audit("web-admin", f"wechat_{mode}", str(target or body.get("keyword", "")), "scope=web")
    if mode == "find":
        res = await state.wechat.find_chats(target, limit=int(body.get("limit", 15)))
    elif mode == "search":
        res = await state.wechat.search_messages(
            keyword=body.get("keyword", ""),
            target=target,
            time_range=body.get("time_range", ""),
            context_size=int(body.get("context_size", 3)),
        )
    elif mode == "media":
        res = await state.wechat.parse_media(
            message_id=body.get("message_id"),
            file_path=body.get("file_path", ""),
            url=body.get("url", ""),
            kind=body.get("kind", "auto"),
        )
    else:
        res = await state.wechat.summarize_chat(
            target=target,
            time_range=body.get("time_range", "today"),
            focus_query=body.get("focus_query", ""),
        )
    if "error" in res:
        return JSONResponse(res, status_code=502)
    return res


# ----------------------------------------------------------------- static SPA
if DIST_DIR.exists():
    app.mount("/assets", StaticFiles(directory=DIST_DIR / "assets"), name="assets")


@app.get("/")
async def index():
    index_file = DIST_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return HTMLResponse("dashboard not built. run: cd dashboard && npm install && npm run build")


@app.get("/{full_path:path}")
async def spa_fallback(full_path: str):
    if full_path == "api" or full_path.startswith("api/"):
        return JSONResponse({"detail": "not found"}, status_code=404)
    f = DIST_DIR / full_path
    if f.is_file():
        return FileResponse(f)
    index_file = DIST_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return HTMLResponse("dashboard not built")
