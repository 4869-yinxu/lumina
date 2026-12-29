# Lumina v0.4 Pure-Harness & Group Workspace Architecture Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor Lumina into a clean, concurrent, multi-workspace OneBot 11 Harness Agent that preserves its single-container "everything converges to `Tool`" philosophy while fixing all 26 audited architectural defects and onboarding group `1139553374` with isolated `lark-mcp`, `taojin-manual-lookup` (`SKILL.md`), and resilient per-group LLM routing.

**Architecture:** Keep Lumina as a single-container Python 3.12 + FastAPI + SQLite WAL application directly over OneBot 11 (SnowLuma), replacing scattered global mutable state and ad-hoc `loop.py` patches with six cohesive deep modules: `ResilientProviderRouter` (+ dual-protocol `EmbeddingClient`), `GroupConfig` Workspace Profiles, `ManagedMcpHub` (dedicated lifecycle task + stdio/SSE/Streamable HTTP + secret-safe YAML), `SkillStore` (`SKILL.md` 3-tier progressive disclosure), WAL-indexed `MemoryStore` (with ambient group stream) + FTS5 `KnowledgeBase`, and a 7-stage per-scope serialized / cross-group concurrent conversation pipeline coordinated by `RuntimeContainer`.

**Tech Stack:** Python 3.12, FastAPI, `aiosqlite` (SQLite WAL + FTS5), `httpx`, `openai` AsyncOpenAI SDK, `mcp` Python SDK (`stdio_client`, `sse_client`, `streamablehttp_client`), APScheduler, Vue 3 + Vite (`dashboard/`), `pytest` + `pytest-asyncio`.

**Spec:** `/Users/a4869/.gemini/antigravity/brain/84d9080d-5360-4e9e-ad23-0f826990155a/lumina_architecture_survey_and_v2_design.md` and `/Users/a4869/project/ai-bot/lumina/ARCHITECTURE.md`

## Global Constraints

- Preserve single-container deployment (`python:3.12-slim-bookworm` + Node 22) directly talking to SnowLuma OneBot HTTP/WS; SnowLuma actions never go through MCP.
- Everything callable (OneBot actions, built-in tools, Plugins, MCP servers) must register into `ToolRegistry` as a `Tool` and pass unified permission & workspace scoping.
- Skills remain zero-code, zero-state procedural prompts (`SKILL.md` directories + backward-compatible `data/skills.json` entries).
- Existing runtime files under `/Users/a4869/project/ai-bot/lumina/data/` (`lumina.db`, `knowledge.db`, `group_config.json`, `personas.json`, `permissions.json`, `skills.json`, `profiles.json`, `allowlist.json`) and `providers.yaml` / `mcp_servers.yaml` must migrate and load seamlessly without data loss.
- Never write resolved environment variable secrets back into `mcp_servers.yaml` or `providers.yaml`, and never expose raw API keys in logs or API responses.

## Review Focus

1. **Unconfigured / legacy groups in `group_config.json`:** Existing entries like `{"715440651": {"reply_mode": "mention_only"}}` and brand-new groups not in `group_config.json` must retain `casual` mode, global default provider (`glm`), `mention_only`, whale persona + memes, and zero access to group-restricted MCP servers (`lark`).
2. **Group-restricted MCP leak via `developer` role or semantic search:** When `lark` MCP is configured with `groups: ["1139553374"]`, a user (even with `developer` permission!) chatting in group `715440651`, `1078607099`, or private chat must never see or execute `mcp_lark_*` tools, whereas a regular `user`-level member in group `1139553374` must be able to trigger `safe` `mcp_lark_*` read tools.
3. **Primary group provider returning 503/402 during multi-step ReAct loop:** When group `1139553374` sets `provider_id="antigravity"` and `fallback_providers=["glm"]`, and `antigravity` returns HTTP 503, `ProviderManager` must place `antigravity` into a 60s cooldown on step 1 and route steps 2..N directly to `glm` without re-hitting `antigravity` or touching unconfigured non-fallback providers.
4. **Malformed tool-call JSON or legitimate bracketed output from small models:** Malformed `tc.function.arguments` from `glm-4-flash` must feed a tool error back into the ReAct loop for self-correction instead of crashing `complete()`; replies starting with `[结论]` or `[10:30]` must not have their brackets stripped by `_sanitize_reply`.
5. **Cross-task MCP stop/delete and `${ENV}` preservation:** Stopping an MCP server from a FastAPI HTTP request task after it was started during boot must cleanly exit its dedicated background task without `anyio` cancel-scope errors, purge its tools from `ToolRegistry`, and saving a new MCP server via Web API must keep `${MINERU_API_TOKEN}` intact on disk.

---

## File Structure Map

- **LLM & Embedding (`lumina/llm/`)**
  - Modify: `lumina/llm/base.py` — add `raw_error: str | None = None` to `ToolCall` and optional routing kwargs to `LLMProvider.complete`.
  - Modify: `lumina/llm/openai_compat.py` — add request timeout, empty-key handling, `provider_type` metadata (`chat` / `vision` / `multimodal`), and safe `json.loads` capture into `ToolCall.raw_error`.
  - Modify: `lumina/llm/provider_manager.py` — implement per-call `preferred` / `fallback_override` / `require_vision`, 60s failure cooldown circuit-breaker, strict explicit fallback ordering, and full `(base_url, model, api_key)` in `get_embedding_config`.
  - Create: `lumina/llm/embedding.py` — `EmbeddingClient` supporting both OpenAI `/v1/embeddings` (with Bearer `api_key`) and Ollama `/api/embed` fallback.
- **Workspace, Tool Governance & `SKILL.md` (`lumina/tools/` & `lumina/agent/`)**
  - Modify: `lumina/agent/group_config.py` — `WorkspaceProfile` dataclass + backward-compatible `GroupConfig.get_workspace(group_id)` / `update_workspace(group_id, patch)`.
  - Modify: `lumina/tools/registry.py` — add `allowed_groups`, `mcp_server`, `plugin_name`, `enabled` flag, `remove*()` methods, `on_change` callbacks, and strict workspace MCP/tool boundary enforcement before user-rank bypass.
  - Modify: `lumina/agent/tool_retriever.py` — use `EmbeddingClient`, accept pre-filtered candidate tools (`select_from(tools, query, k)`), and support `invalidate()` / `rebuild()`.
  - Modify: `lumina/agent/skills.py` — 3-tier `SKILL.md` directory loader (`skills/`, `data/skills/`, external registered dirs) + `skills.json` compatibility + group scoping + `read_skill_tool` (`read_skill(name, reference="")` with path-traversal guard).
  - Modify: `lumina/agent/persona.py` — `resolve(group_id, user_id, prefer_group=False)` so workspace-bound personas override personal casual personas in `assistant` workspaces.
  - Delete dead files: `lumina/agent/tool_router.py`, `lumina/sandbox/runner.py`, `lumina/sandbox/__init__.py`, `tests/test_sandbox.py`.
- **Managed MCP Hub (`lumina/mcp_client.py`)**
  - Modify: `lumina/mcp_client.py` — dedicated task runner per server (fixing `anyio` cancel scope), support `transport: stdio | sse | streamable_http`, `call_tool` timeout + 1x auto-reconnect, `isError` handling, 64-char tool name normalization, `groups` config support, and `read_raw_mcp_config()` vs `load_mcp_config()` separation.
- **Memory, FTS5 Knowledge & Async Side-Effects (`lumina/memory/` & `lumina/agent/`)**
  - Modify: `lumina/memory/store.py` — persistent WAL `aiosqlite` connection, schema auto-migration (`user_id`, `sender_name`, `message_id`, `reply_to_id`, `is_ambient`, `tool_summary`), `idx_messages_scope_id` index, `append_event()`, `recent()` with `max_chars` budget excluding pure ambient rows when building `user/assistant` turns, and `recent_ambient()` for real group chat stream + `message_id`s.
  - Modify: `lumina/agent/knowledge.py` — persistent WAL connection, `idx_kb_ns` index, FTS5 `kb_docs_fts` + CJK fallback search, `group:{gid}` + `user:{uid}` multi-namespace tools, and `delete_any(doc_id)`.
  - Modify: `lumina/agent/profile.py` & `lumina/agent/stats.py` — atomic `.tmp` writes, target-user-only fact extraction with `max_facts=15` cap.
- **Concurrent Pipeline, Loop Cleanup & Plugin/Scheduler Lifecycle**
  - Modify: `lumina/onebot/client.py` & `lumina/onebot/events.py` — CQ-to-semantic text normalizer `normalize_cq_text()`, per-scope serialized / cross-group concurrent WS event dispatcher, remove dead `connect_ws`.
  - Modify: `lumina/agent/loop.py` — slim `ALWAYS_ON` to 14 universal tools, remove hardcoded QZone/MinerU/WeChat/"精华" hacks, inject ambient group stream (with `message_id`s), support workspace `style_mode` (`casual` vs `assistant`), route to workspace `provider_id`/`fallback_providers` + `require_vision`, handle `ToolCall.raw_error` self-correction, `ContextVar` batch guard, non-destructive `_sanitize_reply`, and background `asyncio.create_task` profile extraction.
  - Modify: `lumina/agent/plugins.py`, `lumina/agent/reminders.py`, `lumina/agent/task.py`, `plugins/qzone/main.py` — real plugin `running` state + tool/job pause on stop, timezone from settings, write scheduled outputs to `MemoryStore`, dynamic `get_provider` callback in `qzone`.
- **RuntimeContainer, Web API & Dashboard (`lumina/runtime.py`, `lumina/main.py`, `lumina/web.py`, `dashboard/`)**
  - Create: `lumina/runtime.py` — typed `RuntimeContainer` coordinating provider/MCP/plugin/allowlist/auth hot reloads.
  - Modify: `lumina/main.py` & `lumina/web.py` — wire `RuntimeContainer`, ambient recording before `mention_only` gate, workspace CRUD endpoints (`/api/groups`), `SKILL.md` endpoints (`/api/skills`), secret-safe `/api/mcp` with `groups`, password token invalidation & empty-string clearing in `PUT /api/config`.
  - Modify: `dashboard/src/views/Extensions.vue` (and `Providers.vue` / `Groups` section) — add Group Workspace configuration UI (`style_mode`, `provider_id`, `enabled_mcp_servers`, `enabled_skills`) and rebuild `dashboard/dist`.

---

### Task 1: Resilient LLM Router, JSON Self-Healing & Dual-Protocol Embedding Client

**Files:**
- Modify: `lumina/llm/base.py`
- Modify: `lumina/llm/openai_compat.py`
- Modify: `lumina/llm/provider_manager.py`
- Create: `lumina/llm/embedding.py`
- Test: `tests/test_provider_manager.py`, `tests/test_llm.py`

**Interfaces:**
- Produces:
  - `ToolCall(id: str, name: str, arguments: dict, raw_error: str | None = None)` in `lumina/llm/base.py`
  - `ProviderManager.complete(messages, tools, max_tokens=2048, *, preferred: str | None = None, fallback_override: list[str] | None = None, require_vision: bool = False) -> ChatResponse`
  - `get_embedding_config(cfg: dict | None) -> tuple[str, str, str] | None` returning `(base_url, model, api_key)`
  - `EmbeddingClient(base_url: str, model: str, api_key: str = "").embed(texts: list[str]) -> list[list[float]]` in `lumina/llm/embedding.py`

- [ ] **Step 1: Write failing tests in `tests/test_provider_manager.py` and `tests/test_llm.py`**

Add tests pinning:
1. `test_cooldown_skips_failed_primary_and_never_calls_unlisted_provider`: `providers={"antigravity": Failing(503), "glm": Ok("glm-ok"), "expensive": Ok("bad")}`, `default="glm"`, `fallback=[]`; calling `complete(..., preferred="antigravity", fallback_override=["glm"])` returns `"glm-ok"`, never calls `"expensive"`, and a second call within 60s skips `"antigravity"` immediately (`antigravity.calls == 1`).
2. `test_require_vision_prefers_vision_provider`: when `require_vision=True` and primary is `type="chat"` while `"vlm"` has `provider_type="vision"`, routes to `"vlm"`.
3. `test_malformed_tool_json_captured_in_raw_error`: in `tests/test_llm.py`, mocking `OpenAICompatProvider` response with `arguments='{"city": "重庆"'` returns `ToolCall(arguments={}, raw_error=...)` instead of raising `JSONDecodeError`.
4. `test_embedding_client_openai_and_ollama_protocols`: `EmbeddingClient` tries `/v1/embeddings` with `Authorization: Bearer <key>` when `api_key` is set (or `/v1` in `base_url`) and `/api/embed` for Ollama (`:11434` / empty key).

- [ ] **Step 2: Run tests to verify failure**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest tests/test_provider_manager.py tests/test_llm.py -v`
Expected: FAIL (missing kwargs `preferred`, `raw_error`, `EmbeddingClient`, and unlisted provider gets called).

- [ ] **Step 3: Implement router resilience, malformed JSON capture, and `EmbeddingClient`**

- In `lumina/llm/base.py`: add `raw_error: str | None = None` to `ToolCall`.
- In `lumina/llm/openai_compat.py`: add `provider_type: str = "chat"` and `timeout: float = 60.0`; pass `api_key=api_key or "EMPTY"` to `AsyncOpenAI(..., timeout=timeout)`; wrap `json.loads(tc.function.arguments)` in `try/except json.JSONDecodeError as e` setting `arguments={}` and `raw_error=f"Invalid JSON arguments: {e}. Raw: {tc.function.arguments[:200]}"`.
- In `lumina/llm/provider_manager.py`: store `cooldown_seconds: float = 60.0` and `_cooldown_until: dict[str, float]` (`time.monotonic()`); build candidate `order` strictly from `[preferred] + (fallback_override if fallback_override is not None else [self.default] + self.fallback)` deduplicated (never appending arbitrary `self.providers` keys!); if `require_vision`, prepend any available `vision`/`multimodal` provider; skip providers currently in cooldown unless all candidates are in cooldown (in which case try the earliest-expiring candidate); update `get_embedding_config` to return `(base_url, model, api_key)` (3-tuple).
- Create `lumina/llm/embedding.py` with `EmbeddingClient.embed(texts)`: if `api_key` is non-empty or `base_url.rstrip("/").endswith("/v1")`, POST `{base_url}/embeddings` (or `/v1/embeddings`) with OpenAI payload `{"model": model, "input": texts}` and parse `data[*].embedding`; otherwise POST `{base_url}/api/embed` with `{"model": model, "input": texts}` and fall back to `/v1/embeddings` on 404.

- [ ] **Step 4: Run tests to verify pass**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest tests/test_provider_manager.py tests/test_llm.py -v`
Expected: PASS.

- [ ] **Step 5: Commit Task 1**

```bash
cd /Users/a4869/project/ai-bot/lumina && git add lumina/llm/ tests/test_provider_manager.py tests/test_llm.py && git commit -m "feat(llm): add circuit-breaker cooldown, per-group routing, JSON self-healing, and unified EmbeddingClient"
```

---

### Task 2: Group Workspace Profiles, Scoped ToolRegistry/Retriever & `SKILL.md` Progressive Engine

**Files:**
- Modify: `lumina/agent/group_config.py`
- Modify: `lumina/tools/registry.py`
- Modify: `lumina/agent/tool_retriever.py`
- Modify: `lumina/agent/skills.py`
- Modify: `lumina/agent/persona.py`
- Delete: `lumina/agent/tool_router.py`, `lumina/sandbox/runner.py`, `lumina/sandbox/__init__.py`, `tests/test_sandbox.py`
- Test: `tests/test_tool_registry.py`, `tests/test_discovery.py`, `tests/test_workspaces_and_skills.py` (new)

**Interfaces:**
- Consumes: `EmbeddingClient` from `lumina/llm/embedding.py`
- Produces:
  - `WorkspaceProfile` dataclass & `GroupConfig.get_workspace(group_id: int | str | None) -> WorkspaceProfile`, `GroupConfig.update_workspace(group_id: int | str, patch: dict) -> dict` in `lumina/agent/group_config.py`
  - `Tool(..., allowed_groups: set[str] | None = None, mcp_server: str | None = None, plugin_name: str | None = None, enabled: bool = True)`
  - `ToolRegistry.remove(name: str)`, `remove_by_mcp(server: str) -> int`, `remove_by_plugin(plugin: str) -> int`, `set_plugin_enabled(plugin: str, enabled: bool)`, `enabled_tools(level: str, context: dict | None) -> list[Tool]`, `add_change_listener(cb: Callable[[], None])`
  - `ToolRetriever(embedding_client: EmbeddingClient).select_from(candidates: list[Tool], query: str, k: int = 10) -> list[str]`, `mark_dirty()`
  - `SkillStore(json_path: str, skill_dirs: list[str] | None = None)` with `catalog_for_group(group_id, enabled_skills: list[str] | None) -> list[dict]`, `match(message: str, group_id=None, enabled_skills=None) -> list[dict]`, `read_skill_content(name: str, reference: str = "") -> dict`, and `read_skill_tool(store: SkillStore) -> Tool`
  - `PersonaStore.resolve(group_id, user_id, *, prefer_group: bool = False) -> str | None`

- [ ] **Step 1: Write failing tests in `tests/test_workspaces_and_skills.py` and `tests/test_tool_registry.py`**

Pin:
1. Legacy `{"715440651": {"reply_mode": "mention_only"}}` loads as `WorkspaceProfile(reply_mode="mention_only", style_mode="casual", inject_memes=True, provider_id=None)`; `assistant` mode defaults `inject_memes=False` and `inject_cross_group_profile=False`.
2. Group-restricted MCP tool (`Tool(name="mcp_lark_wiki", risk="safe", mcp_server="lark", allowed_groups={"1139553374"})`):
   - Invisible (`_enabled == False`) in group `715440651` and private chat **even when `level="developer"`**!
   - Visible (`_enabled == True`) in group `1139553374` **even when `level="user"`**!
   - Also invisible in a group whose `WorkspaceProfile.enabled_mcp_servers` is explicitly `["mineru"]`.
3. `ToolRegistry.remove_by_mcp("lark")` removes all `mcp_lark_*` tools and triggers change listeners.
4. `SkillStore` discovers a real `SKILL.md` directory (with YAML frontmatter + Markdown body + `references/feishu-read.md`), scopes it to `enabled_skills=["taojin-manual-lookup"]` in group `1139553374` (hidden from `715440651`), loads body/reference via `read_skill`, and rejects `reference="../../etc/passwd"` traversal.
5. `PersonaStore.resolve(1139553374, 12345, prefer_group=True)` returns the group persona even if user `12345` bound a personal casual persona.

- [ ] **Step 2: Run tests to verify failure**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest tests/test_workspaces_and_skills.py tests/test_tool_registry.py tests/test_discovery.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `WorkspaceProfile`, scoped `ToolRegistry`/`ToolRetriever`, `SKILL.md` engine, and remove dead files**

- Implement `WorkspaceProfile` and backward-compatible `GroupConfig` methods (`reply_mode()` preserved).
- Update `Tool` & `ToolRegistry._enabled`:
  1. Check `if not tool.enabled: return False`.
  2. Check `tool.allowed_groups`: if non-empty, require `context` with `str(context.get("group_id") or "") in tool.allowed_groups` (unless `context.get("is_web") and context.get("workspace_group_id")` matches).
  3. If `context` carries `workspace_mcp_servers` (not `None`) and `tool.mcp_server`: require `tool.mcp_server in workspace_mcp_servers`.
  4. Then run existing `PermissionStore.check_tool_acl` / `_LEVEL_RANK` check.
- Update `ToolRetriever` to cache embeddings per `(tool.name, tool.description)` hash so incremental rebuilds on `select_from(candidates, query, k)` only embed new/changed tools!
- Upgrade `SkillStore` to parse YAML frontmatter (`yaml.safe_load`) from `SKILL.md` folders alongside `skills.json`, enforce `groups` / `enabled_skills` scoping, and expose `read_skill_tool` (`Path.resolve().is_relative_to(skill_dir.resolve())` check).
- Update `PersonaStore.resolve` with `prefer_group: bool = False`.
- Delete `lumina/agent/tool_router.py`, `lumina/sandbox/runner.py`, `lumina/sandbox/__init__.py`, `tests/test_sandbox.py`.

- [ ] **Step 4: Run tests to verify pass**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest tests/test_workspaces_and_skills.py tests/test_tool_registry.py tests/test_discovery.py tests/test_permissions.py -v`
Expected: PASS.

- [ ] **Step 5: Commit Task 2**

```bash
cd /Users/a4869/project/ai-bot/lumina && git add -A lumina/agent/group_config.py lumina/tools/registry.py lumina/agent/tool_retriever.py lumina/agent/skills.py lumina/agent/persona.py lumina/agent/tool_router.py lumina/sandbox tests/ && git commit -m "feat(workspace): add GroupWorkspace profiles, scoped ToolRegistry, and SKILL.md progressive engine"
```

---

### Task 3: Managed Multi-Transport MCP Hub & Secret-Safe Config Persistence

**Files:**
- Modify: `lumina/mcp_client.py`
- Modify: `lumina/onebot/schema.py` (remove dead `to_openai_tool`)
- Test: `tests/test_mcp_client.py` (new)

**Interfaces:**
- Consumes: `Tool`, `ToolRegistry` from `lumina/tools/registry.py`
- Produces:
  - `McpClient(name: str, command: str = "", args: list[str] | None = None, env: dict | None = None, *, transport: str = "stdio", url: str = "", headers: dict | None = None, groups: list[str] | None = None, risk: str = "safe", call_timeout: float = 45.0)`
  - `McpClient.start() -> None`, `McpClient.close() -> None` (safe to call from ANY asyncio Task!), `McpClient.list_tools() -> list`, `McpClient.call_tool(tool_name: str, arguments: dict) -> dict`
  - `read_raw_mcp_config(path: str) -> list[dict]` (unexpanded `${ENV}` for YAML persistence) and `load_mcp_config(path: str) -> list[dict]` (expanded env in memory)
  - `save_raw_mcp_config(path: str, servers: list[dict]) -> None`
  - `mcp_tool_to_agent_tool(client: McpClient, t, risk: str = "safe", allowed_groups: set[str] | None = None) -> Tool`

- [ ] **Step 1: Write failing tests in `tests/test_mcp_client.py`**

Pin:
1. `test_cross_task_start_and_close_no_cancel_scope_error`: start `McpClient` (using an inline `python3 -c` mock MCP stdio server or fake transport context) in Task A and call `await client.close()` in a separate `asyncio.create_task` Task B — exits cleanly with zero `RuntimeError`.
2. `test_call_tool_timeout_is_error_and_auto_reconnect`: `call_tool` enforces `call_timeout`, surfaces `result.isError=True` as `{"error": ..., "is_error": True}`, and reconnects once if the underlying session raises broken pipe / closed error.
3. `test_raw_mcp_config_preserves_env_placeholders`: saving a server via `read_raw_mcp_config` + `save_raw_mcp_config` keeps `${MINERU_API_TOKEN}` literal on disk even when `os.environ["MINERU_API_TOKEN"] = "secret-123"`.
4. `test_mcp_tool_name_sanitized_and_group_scoped`: tool names with dots/slashes exceeding 64 chars are sanitized (`<= 64` chars, `[a-zA-Z0-9_-]`) while still invoking the original `t.name` on the remote MCP server, and `client.groups=["1139553374"]` sets `Tool.allowed_groups={"1139553374"}` and `Tool.mcp_server=client.name`.

- [ ] **Step 2: Run tests to verify failure**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest tests/test_mcp_client.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement dedicated-task multi-transport `McpClient` and raw config helpers**

- Inside `McpClient.start()`, spawn a dedicated `self._runner_task = asyncio.create_task(self._lifecycle_loop())` that enters `AsyncExitStack` (`stdio_client` for `stdio`, `sse_client` for `sse`, `streamablehttp_client` for `streamable_http` / `http`), initializes `ClientSession`, signals `self._ready_event`, and waits on `self._stop_event` before exiting `AsyncExitStack` **inside the same `_runner_task`**.
- `close()` simply sets `self._stop_event.set()` and `await self._runner_task`, making cross-task shutdown from FastAPI routes 100% safe.
- Wrap `session.call_tool` in `asyncio.wait_for(..., timeout=self.call_timeout)`; on transport closed error, restart once and retry; check `getattr(result, "isError", False)`.
- Implement `read_raw_mcp_config` / `save_raw_mcp_config` preserving `${VAR}` strings.

- [ ] **Step 4: Run tests to verify pass**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest tests/test_mcp_client.py -v`
Expected: PASS.

- [ ] **Step 5: Commit Task 3**

```bash
cd /Users/a4869/project/ai-bot/lumina && git add lumina/mcp_client.py lumina/onebot/schema.py tests/test_mcp_client.py && git commit -m "feat(mcp): add dedicated lifecycle task, HTTP/SSE transports, auto-reconnect, and secret-safe config persistence"
```

---

### Task 4: WAL Indexed MemoryStore (Ambient Stream + Metadata), FTS5 Group KnowledgeBase & Atomic Scoped Profile

**Files:**
- Modify: `lumina/memory/store.py`
- Modify: `lumina/agent/knowledge.py`
- Modify: `lumina/agent/profile.py`
- Modify: `lumina/agent/stats.py`
- Test: `tests/test_memory.py`, `tests/test_knowledge.py`, `tests/test_profile_isolation.py` (new)

**Interfaces:**
- Produces:
  - `MemoryStore.append(scope: str, role: str, content: str, *, user_id: int | None = None, sender_name: str = "", message_id: int | None = None, reply_to_id: int | None = None, is_ambient: bool = False, tool_summary: str = "") -> None`
  - `MemoryStore.recent(scope: str, limit: int = 20, max_chars: int = 8000) -> list[ChatMessage]` (conversational turns within char budget; appends compact `[上轮工具摘要]` if `tool_summary` exists)
  - `MemoryStore.recent_ambient(scope: str, limit: int = 15) -> list[dict]` (returns recent group messages including `is_ambient=True` with `message_id`, `user_id`, `sender_name`, `content`, `ts`)
  - `MemoryStore.close() -> None`
  - `KnowledgeBase` with FTS5 + bigram/LIKE hybrid search, `delete_any(doc_id: int) -> bool`, and `kb_add_tool` / `kb_query_tool` / `kb_list_tool` / `kb_delete_tool` supporting `scope: "auto" | "group" | "personal"` and `context["kb_namespaces"]`
  - `extract_facts(provider, existing: list[str], user_turns: list[str], target_name: str = "", max_facts: int = 15) -> list[str]` in `lumina/agent/profile.py`

- [ ] **Step 1: Write failing tests in `tests/test_memory.py`, `tests/test_knowledge.py`, and `tests/test_profile_isolation.py`**

Pin:
1. `MemoryStore` auto-migrates a legacy 5-column `messages` SQLite DB without losing rows, creates `idx_messages_scope_id`, records `is_ambient=True` messages with `message_id`, returns them in `recent_ambient()`, excludes pure unaddressed ambient rows from `recent()` assistant/user turn alternation while respecting `max_chars`.
2. `KnowledgeBase` stores a group doc under `group:1139553374` (`"高尔夫打孔毛巾采集规范：禁止出现品牌Logo，尺寸需标注厘米"`), and a multi-keyword query `"高尔夫毛巾 品牌 尺寸"` from a different group member (`user_id=999`, `group_id=1139553374`) finds it via FTS5/token matching, while a user in `group:715440651` cannot see it!
3. `extract_facts` only receives the target user's turns and caps facts at `max_facts=15`.

- [ ] **Step 2: Run tests to verify failure**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest tests/test_memory.py tests/test_knowledge.py tests/test_profile_isolation.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement WAL `MemoryStore`, FTS5 `KnowledgeBase`, and atomic `UserProfileStore`/`StatsStore`**

- In `lumina/memory/store.py`: maintain a lazy-initialized persistent `aiosqlite.Connection` (`PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;`), inspect `PRAGMA table_info(messages)` on init to `ALTER TABLE messages ADD COLUMN ...` for any missing metadata columns, and create `idx_messages_scope_id ON messages(scope, id)`.
- In `lumina/agent/knowledge.py`: persistent WAL connection + `idx_kb_ns ON kb_docs(namespace, id)`; create `VIRTUAL TABLE IF NOT EXISTS kb_docs_fts USING fts5(text, namespace UNINDEXED, tokenize='unicode61')` synced on add/delete, plus CJK token/2-gram fallback scoring when FTS5 yields `< limit` hits so natural-language Chinese questions match reliably without external extensions! Update `kb_*` tools so in a group context `kb_query` searches `["group:{gid}", "user:{uid}"]` (or `context.get("kb_namespaces")`), and `kb_add` accepts `target="personal" | "group"` (group writes require `vip`+ or workspace permission).
- In `lumina/agent/profile.py` & `lumina/agent/stats.py`: write via `.tmp` + `os.replace`, cap `set_facts` at 15 items, and pass `target_name` to `extract_facts`.

- [ ] **Step 4: Run tests to verify pass**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest tests/test_memory.py tests/test_knowledge.py tests/test_profile_isolation.py -v`
Expected: PASS.

- [ ] **Step 5: Commit Task 4**

```bash
cd /Users/a4869/project/ai-bot/lumina && git add lumina/memory/store.py lumina/agent/knowledge.py lumina/agent/profile.py lumina/agent/stats.py tests/test_memory.py tests/test_knowledge.py tests/test_profile_isolation.py && git commit -m "feat(memory): add WAL ambient message stream, FTS5 group knowledge base, and isolated user profile extraction"
```

---

### Task 5: 7-Stage Concurrent Pipeline, Pure ReAct Loop & Real Plugin/Scheduler Lifecycle

**Files:**
- Modify: `lumina/onebot/events.py`
- Modify: `lumina/onebot/client.py`
- Modify: `lumina/agent/loop.py`
- Modify: `lumina/agent/plugins.py`
- Modify: `lumina/agent/reminders.py`
- Modify: `lumina/agent/task.py`
- Modify: `plugins/qzone/main.py`
- Modify: `plugins/voice_tts/main.py`
- Modify: `plugins/music_plus/main.py`
- Test: `tests/test_agent_loop.py`, `tests/test_onebot_client.py`, `tests/test_reminders.py`

**Interfaces:**
- Consumes: Tasks 1–4 interfaces
- Produces:
  - `normalize_cq_text(event: MessageEvent) -> tuple[str, int | None]` in `lumina/onebot/events.py` returning `(clean_text, reply_to_id)`
  - Per-key concurrent dispatcher in `OneBotClient.serve_ws` (different groups execute concurrently; same group/user executes sequentially via per-scope lock)
  - `Agent.record_ambient(event: MessageEvent) -> None` (records clean text + `message_id` for unaddressed `mention_only` group messages)
  - Pure 7-stage `Agent.handle_message(event: MessageEvent, ...)` using `GroupConfig.get_workspace(event.group_id)`:
    - Slimmed 14-tool `ALWAYS_ON`
    - Workspace `style_mode` (`assistant` skips whale `SYSTEM_PROMPT`, skips `MemeStore`, skips cross-group `profile_store`)
    - Automatic injection of `recent_ambient` (last 12 group messages with real `message_id`, sender, text — replacing hardcoded `"精华"|"撤回"` keyword hack!)
    - Generic developer-tool prompt-injection guard whenever any `developer`-risk tool is registered
    - Tool JSON `raw_error` self-correction turn
    - `context["_suppress_text_reply"]` support for plugins that already delivered media (`voice_tts` / `music_plus` optional flag)
    - Non-destructive `_sanitize_reply(text, known_speaker="")` (never strips `[结论]` or `[10:30]`)
    - Background `asyncio.create_task` profile extraction using only the current user's own messages
  - `PluginManager` tracking `plugin_name` on registered tools & scheduler job prefixes, with real `running` state (`start(name)` / `stop(name)`)

- [ ] **Step 1: Write failing tests in `tests/test_agent_loop.py` and `tests/test_onebot_client.py`**

Pin:
1. `test_ambient_stream_visible_after_mention_only_messages`: 3 unmentioned group messages recorded via `agent.record_ambient(...)`, followed by `@bot 把我刚才发的第二条设为精华` -> system context automatically contains all 3 `message_id`s and clean text without needing `"精华"` keyword hacks!
2. `test_assistant_workspace_isolates_memes_persona_provider_and_skills`: group `1139553374` configured with `style_mode="assistant"`, `provider_id="antigravity"`, `fallback_providers=["glm"]`, `enabled_mcp_servers=["lark"]`, `enabled_skills=["taojin"]` does NOT include `"白米饭"` / whale memes or casual slang prompt, routes to `"antigravity"`, and exposes `read_skill` + `taojin` catalog; meanwhile group `1078607099` keeps casual whale persona + memes and cannot see `lark` or `taojin`.
3. `test_sanitize_reply_preserves_legitimate_brackets`: `_sanitize_reply("[结论] 先查飞书手册")` == `"[结论] 先查飞书手册"`, while `_sanitize_reply("[司马当活马懿] [CQ:reply,id=1][CQ:at,qq=2] 你好", known_speakers={"司马当活马懿"})` == `"你好"`.
4. `test_malformed_tool_json_triggers_self_correction_turn`: when LLM emits `ToolCall(raw_error="Invalid JSON...")`, `_run_loop` appends a `tool` error result and lets the LLM retry on the next step and succeed.
5. `test_ws_dispatches_different_groups_concurrently`: in `tests/test_onebot_client.py`, a slow handler on `group:1` (`sleep(0.2)`) does not block `group:2` from completing in `< 0.08s`.

- [ ] **Step 2: Run tests to verify failure**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest tests/test_agent_loop.py tests/test_onebot_client.py tests/test_reminders.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement concurrent WS dispatch, 7-stage `Agent` pipeline, clean `ALWAYS_ON`, and real plugin/scheduler lifecycle**

- In `lumina/onebot/events.py` & `client.py`: add `normalize_cq_text`, remove dead `connect_ws`, dispatch each event in `asyncio.create_task` guarded by a per-scope `asyncio.Lock` (`f"group:{gid}"` or `f"priv:{uid}"`).
- In `lumina/agent/loop.py`:
  - Slim `ALWAYS_ON` to 14 core tools; move MinerU / QZone operational notes into default seed skills (`data/skills.json` / `Tool` descriptions) so `loop.py` has zero plugin-specific hardcoded strings!
  - Split prompt templates into `CASUAL_SYSTEM_PROMPT` and `ASSISTANT_SYSTEM_PROMPT` (sharing universal tool rules for reminders/KB/message_id/search_tools/read_skill).
  - Replace `self._in_batch` with `_IN_BATCH: ContextVar[bool]`.
  - Filter tool retrieval candidates via `self.registry.enabled_tools(level, context)` *before* `self.router.select_from(...)`.
  - Move profile extraction into `asyncio.create_task(self._extract_profile_bg(scope, event.user_id, label))` filtering `MemoryStore` rows by `user_id == event.user_id`.
- In `lumina/agent/plugins.py`, `reminders.py`, `task.py`, `plugins/qzone/main.py`: tag plugin-registered tools with `plugin_name`, persist enabled state in `data/plugins_state.json`, pause/resume plugin tools & cron jobs on `stop`/`start`, append scheduled cron/reminder group messages to `MemoryStore`, fix `list_jobs()` metadata for `task` deadline jobs, use `settings.timezone` in `task.py`, and use dynamic `context["get_provider"]()` in `plugins/qzone/main.py`.

- [ ] **Step 4: Run tests to verify pass**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest tests/test_agent_loop.py tests/test_onebot_client.py tests/test_reminders.py -v`
Expected: PASS.

- [ ] **Step 5: Commit Task 5**

```bash
cd /Users/a4869/project/ai-bot/lumina && git add lumina/onebot/ lumina/agent/ plugins/ tests/test_agent_loop.py tests/test_onebot_client.py tests/test_reminders.py && git commit -m "feat(pipeline): implement 7-stage concurrent conversation pipeline, ambient stream context, and real plugin lifecycle"
```

---

### Task 6: `RuntimeContainer` Hot-Reload Unification, Workspace Web API & Vue 3 Dashboard Upgrade

**Files:**
- Create: `lumina/runtime.py`
- Modify: `lumina/main.py`
- Modify: `lumina/web.py`
- Modify: `dashboard/src/views/Extensions.vue`
- Test: `tests/test_web_api.py`

**Interfaces:**
- Consumes: Tasks 1–5 modules
- Produces:
  - `RuntimeContainer` in `lumina/runtime.py` holding typed references and unified hot-reload methods: `reload_providers()`, `start_mcp(cfg)`, `stop_mcp(name)`, `delete_mcp(name)`, `update_allowlist(names)`, `update_runtime_config(patch)`
  - Extended Web API endpoints (100% backward compatible with existing frontend calls):
    - `GET /api/groups`, `PUT /api/groups/{gid}`, `DELETE /api/groups/{gid}` supporting full `WorkspaceProfile` (`reply_mode`, `enabled`, `style_mode`, `provider_id`, `fallback_providers`, `persona_id`, `enabled_mcp_servers`, `enabled_skills`, `kb_namespaces`)
    - `GET /api/skills` returning both `SKILL.md` skills (`kind: "skill_md"`) and JSON skills (`kind: "json"`), plus `POST /api/skills/reload`
    - `POST /api/mcp`, `POST /api/mcp/{name}/stop`, `DELETE /api/mcp/{name}` using `read_raw_mcp_config` / `save_raw_mcp_config`, `groups` field, `ToolRegistry.remove_by_mcp`, and `ToolRetriever.mark_dirty()`
    - `PUT /api/config` allowing empty-string resets (`val is not None`) and clearing `AUTH_TOKENS` when `admin_password` changes
  - Rebuilt Vue 3 bundle in `dashboard/dist` with Group Workspace configuration cards

- [ ] **Step 1: Write failing tests in `tests/test_web_api.py`**

Pin:
1. `PUT /api/groups/1139553374` saves and returns full workspace fields (`style_mode="assistant"`, `provider_id="antigravity"`, `fallback_providers=["glm"]`, `enabled_mcp_servers=["lark"]`, `enabled_skills=["taojin-manual-lookup"]`).
2. `POST /api/mcp/{name}/stop` and `DELETE /api/mcp/{name}` remove `mcp_{name}_*` tools from `GET /api/tools`, and `POST /api/mcp` preserves `${ENV}` placeholders on disk.
3. `PUT /api/config` with `{"tavily_api_key": ""}` clears the key, and changing `admin_password` invalidates existing bearer tokens (`401` on next request with old token).
4. `DELETE /api/kb/{doc_id}` uses `state.kb.delete_any(doc_id)`.

- [ ] **Step 2: Run tests to verify failure**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest tests/test_web_api.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `RuntimeContainer`, update `main.py` & `web.py`, and build updated Vue 3 Dashboard**

- Create `lumina/runtime.py` (`RuntimeContainer`, aliased to `web.state` for test compatibility) so every config/provider/MCP/allowlist mutation updates all live references atomically.
- Wire `agent.record_ambient(event)` in `main.py` right before `should_ignore_group_message(...)`, and suppress sending a duplicate text message when `reply == ""` or suppressed.
- Upgrade `/api/groups*`, `/api/skills*`, `/api/mcp*`, `/api/kb*`, and `/api/config` in `lumina/web.py`.
- Enhance the Groups / Workspaces panel in `dashboard/src/views/Extensions.vue` so each group card supports configuring `reply_mode`, `style_mode` (闲聊群友 / 专业助手), preferred model, allowed MCP servers, and bound skills (including `SKILL.md` badges), then run `cd /Users/a4869/project/ai-bot/lumina/dashboard && npm run build`.

- [ ] **Step 4: Run full test suite & frontend build verification**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest -v`
Expected: 100% PASS across all existing and new test files.

- [ ] **Step 5: Commit Task 6**

```bash
cd /Users/a4869/project/ai-bot/lumina && git add lumina/runtime.py lumina/main.py lumina/web.py dashboard/ tests/test_web_api.py && git commit -m "feat(web): add RuntimeContainer hot-reload, Group Workspace API, and Dashboard workspace controls"
```

---

### Task 7: Live Onboarding of Group `1139553374` (`lark-mcp` Host Bridge + `taojin-manual-lookup` + Routing), `ARCHITECTURE.md` Sync & Docker Verification

**Files:**
- Modify: `/Users/a4869/project/ai-bot/lumina/ARCHITECTURE.md`
- Runtime config (gitignored / local deployment):
  - Copy `/Users/a4869/work/淘金出海/.agent/skills/taojin-manual-lookup` -> `/Users/a4869/project/ai-bot/lumina/data/skills/taojin-manual-lookup`
  - Configure macOS LaunchAgent `~/Library/LaunchAgents/com.lumina.lark-mcp.plist` running `@larksuiteoapi/lark-mcp mcp ... -m streamable --host 0.0.0.0 -p 8790` (reusing macOS Keychain `user_access_token`)
  - Update `/Users/a4869/project/ai-bot/lumina/mcp_servers.yaml` (with env-var secret `${LARK_MCP_URL}` or `http://host.docker.internal:8790/mcp`, `groups: ["1139553374"]`), `/Users/a4869/project/ai-bot/lumina/providers.yaml` (add `antigravity` at `http://host.docker.internal:8045/v1` while keeping global `default_provider: glm`), and `/Users/a4869/project/ai-bot/lumina/data/group_config.json` (workspace profile for `1139553374`)

**Interfaces:**
- Consumes: All Tasks 1–6 deliverables
- Produces: Live running `lumina` container + `lark-mcp` host daemon verified end-to-end

- [ ] **Step 1: Update `ARCHITECTURE.md`**

Document the upgraded Group Workspace isolation layer, `SKILL.md` 3-tier progressive disclosure (keeping Skill zero-code/zero-state), ambient group stream, and multi-transport MCP lifecycle while preserving the core "everything converges to `Tool`" decision tree.

- [ ] **Step 2: Provision `lark-mcp` host Streamable HTTP service & stage `taojin-manual-lookup` skill**

- Copy `taojin-manual-lookup` into `lumina/data/skills/taojin-manual-lookup`.
- Start and verify local `lark-mcp` Streamable HTTP endpoint on port `8790` using the existing macOS Keychain session (`cli_abb9fd13c179dbd4`, `-t preset.default,docx.v1.documentBlock.list,wiki.v2.spaceNode.list`).
- Configure `lark` server in `mcp_servers.yaml` with `transport: streamable_http`, `url: http://host.docker.internal:8790/mcp`, `groups: ["1139553374"]`.
- Configure `1139553374` workspace in `data/group_config.json` (`reply_mode: "mention_only"`, `style_mode: "assistant"`, `provider_id: "antigravity"`, `fallback_providers: ["glm"]`, `enabled_mcp_servers: ["lark", "mineru"]`, `enabled_skills: ["taojin-manual-lookup"]`).

- [ ] **Step 3: Rebuild `lumina` container and run end-to-end live verification**

Run: `cd /Users/a4869/project/ai-bot/lumina && pytest -q && docker compose up -d --build lumina`
Then verify inside the running `lumina` container:
1. `lark` MCP tools (`mcp_lark_wiki_v2_space_getNode`, `mcp_lark_docx_v1_document_rawContent`, etc.) load cleanly.
2. Simulated `1139553374` context (`level="user"`) sees `mcp_lark_*` + `taojin-manual-lookup` (`read_skill`) and can read Feishu wiki node `Qwv6wg5cNiGD9akAzaBcFXF3nEM` live!
3. Simulated `715440651` / `1078607099` context (`level="developer"` and `level="user"`) sees **zero** `mcp_lark_*` tools, zero `taojin-manual-lookup` prompt, and retains `大肥鱼` casual persona on `glm-4-flash`.

- [ ] **Step 4: Commit documentation & clean working tree check**

```bash
cd /Users/a4869/project/ai-bot/lumina && git add ARCHITECTURE.md mcp_servers.yaml && git status -sb && git commit -m "docs(arch): document GroupWorkspace, SKILL.md progressive disclosure, and multi-transport MCP"
```
