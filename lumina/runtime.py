from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import httpx
import yaml

from lumina.agent.websearch import web_search_tool
from lumina.llm.embedding import EmbeddingClient
from lumina.llm.provider_manager import (
    ProviderManager,
    _resolve as _resolve_provider_env,
    get_embedding_config,
)
from lumina.mcp_client import (
    McpClient,
    _resolve as _resolve_mcp_env,
    load_mcp_config,
    mcp_tool_to_agent_tool,
    read_raw_mcp_config,
    save_raw_mcp_config,
)

logger = logging.getLogger("lumina")


class RuntimeContainer:
    """统一运行时状态与热重载容器。

    集中管理 ProviderManager、EmbeddingClient/ToolRetriever、MCP 连接池、风险工具白名单
    与管理台会话令牌失效逻辑，消除各路由直接拼改全局属性造成的状态漂移与残留工具问题。
    """

    def __init__(self) -> None:
        self.bot_id: int = 0
        self.settings: Any = None
        self.registry: Any = None
        self.provider: Any = None
        self.retriever: Any = None
        self.scheduler: Any = None
        self.kb: Any = None
        self.agent: Any = None
        self.memory: Any = None
        self.allowlist: set[str] = set()
        self.allowlist_path: Path | None = None
        self.providers_path: Path | None = None
        self.persona: Any = None
        self.permission: Any = None
        self.skill: Any = None
        self.plugins: Any = None
        self.mcp_clients: list[McpClient] = []
        self.mcp_config_path: Path | None = None
        self.task: Any = None
        self.meme: Any = None
        self.profile: Any = None
        self.group_config: Any = None
        self.stats: Any = None
        self.client: Any = None
        self.tts: Any = None
        self.wechat: Any = None
        self.data_dir: Path | None = None

    # -------------------------------------------------------------- providers
    def env_defaults(self) -> dict[str, str]:
        s = self.settings
        if not s:
            return {"api_key": "", "base_url": "", "model": ""}
        return {
            "api_key": s.deepseek_api_key,
            "base_url": s.deepseek_base_url,
            "model": s.deepseek_model,
        }

    def load_providers_raw(self) -> dict:
        try:
            if self.providers_path and Path(self.providers_path).exists():
                return (
                    yaml.safe_load(
                        Path(self.providers_path).read_text(encoding="utf-8")
                    )
                    or {}
                )
        except Exception:  # noqa: BLE001
            pass
        return {"providers": []}

    def resolve_providers_cfg(self, raw_cfg: dict | None = None) -> dict:
        src = raw_cfg if raw_cfg is not None else self.load_providers_raw()
        out = dict(src or {})
        resolved_items = []
        for p in out.get("providers", []) or []:
            if not isinstance(p, dict):
                continue
            item = dict(p)
            for k in ("api_key", "base_url", "model"):
                if k in item:
                    item[k] = _resolve_provider_env(item.get(k, ""))
            resolved_items.append(item)
        out["providers"] = resolved_items
        return out

    def reload_providers(self, raw_cfg: dict | None = None) -> ProviderManager:
        resolved = self.resolve_providers_cfg(raw_cfg)
        new_pm = ProviderManager.from_config(resolved, env_defaults=self.env_defaults())
        self.provider = new_pm
        if self.agent is not None:
            self.agent.provider = new_pm

        retriever = self.retriever or getattr(self.agent, "router", None)
        if retriever is not None and hasattr(retriever, "client"):
            emb = get_embedding_config(resolved)
            if emb:
                new_url, new_model, new_key = emb
            elif self.settings is not None:
                new_url = self.settings.ollama_url
                new_model = self.settings.embedding_model
                new_key = ""
            else:
                new_url, new_model, new_key = "", "", ""
            if new_url and new_model:
                cur = retriever.client
                if (
                    cur.base_url != new_url.rstrip("/")
                    or cur.model != new_model
                    or cur.api_key != (new_key or "")
                ):
                    retriever.client = EmbeddingClient(
                        new_url, new_model, api_key=new_key
                    )
                    retriever.clear_cache()
        return new_pm

    def save_providers(self, raw_cfg: dict) -> ProviderManager:
        if self.providers_path:
            p = Path(self.providers_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".yaml.tmp")
            tmp.write_text(
                yaml.safe_dump(raw_cfg, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            os.replace(tmp, p)
        return self.reload_providers(raw_cfg)

    # -------------------------------------------------------------------- mcp
    @staticmethod
    def _clean_raw_mcp_entry(cfg: dict) -> dict:
        name = str(cfg.get("name") or "").strip()
        url = str(cfg.get("url") or "").strip()
        transport = str(
            cfg.get("transport") or ("streamable_http" if url else "stdio")
        ).strip()
        entry: dict[str, Any] = {"name": name, "transport": transport}
        if url:
            entry["url"] = url
        if cfg.get("headers"):
            entry["headers"] = dict(cfg["headers"])
        if cfg.get("command"):
            entry["command"] = str(cfg["command"]).strip()
        if cfg.get("args"):
            entry["args"] = [str(a) for a in cfg["args"] if str(a).strip()]
        if cfg.get("env"):
            entry["env"] = dict(cfg["env"])
        groups = [str(g).strip() for g in (cfg.get("groups") or []) if str(g).strip()]
        if groups:
            entry["groups"] = groups
        entry["risk"] = str(cfg.get("risk") or "safe")
        return entry

    @staticmethod
    def _resolve_mcp_entry(raw_entry: dict) -> dict:
        item = dict(raw_entry)
        item["url"] = _resolve_mcp_env(item.get("url", ""), os.environ)
        item["env"] = {
            k: _resolve_mcp_env(v, os.environ)
            for k, v in (item.get("env") or {}).items()
        }
        item["headers"] = {
            k: _resolve_mcp_env(v, os.environ)
            for k, v in (item.get("headers") or {}).items()
        }
        return item

    async def _connect_and_register_mcp(self, resolved_cfg: dict) -> tuple[McpClient, int]:
        name = str(resolved_cfg.get("name") or "").strip()
        await self.stop_mcp(name)
        client = McpClient.from_config(resolved_cfg)
        await client.start()
        try:
            tools = await client.list_tools()
        except Exception:
            await client.close()
            raise
        if self.registry is not None:
            for t in tools:
                self.registry.add(
                    mcp_tool_to_agent_tool(
                        client,
                        t,
                        risk=str(resolved_cfg.get("risk") or "safe"),
                    )
                )
        self.mcp_clients.append(client)
        if self.retriever is not None:
            self.retriever.mark_dirty()
        return client, len(tools)

    async def start_mcp(self, cfg_or_name: dict | str, *, persist: bool = False) -> dict:
        if isinstance(cfg_or_name, str):
            name = cfg_or_name.strip()
            if any(c.name == name for c in self.mcp_clients):
                return {"ok": True, "name": name, "already_running": True}
            cfg_path = str(self.mcp_config_path) if self.mcp_config_path else ""
            servers = load_mcp_config(cfg_path)
            target = next((s for s in servers if s.get("name") == name), None)
            if not target:
                return {"not_found": True, "error": f"MCP {name} 不存在"}
            _, count = await self._connect_and_register_mcp(target)
            return {"ok": True, "name": name, "tools": count}

        raw_entry = self._clean_raw_mcp_entry(cfg_or_name)
        name = raw_entry["name"]
        if persist and self.mcp_config_path:
            cfg_path = str(self.mcp_config_path)
            raw_servers = [
                s for s in read_raw_mcp_config(cfg_path) if s.get("name") != name
            ]
            raw_servers.append(raw_entry)
            save_raw_mcp_config(cfg_path, raw_servers)

        resolved_entry = self._resolve_mcp_entry(raw_entry)
        _, count = await self._connect_and_register_mcp(resolved_entry)
        return {"ok": True, "name": name, "tools": count}

    async def stop_mcp(self, name: str) -> bool:
        stopped = False
        for c in list(self.mcp_clients):
            if c.name == name:
                try:
                    await c.close()
                except Exception as e:  # noqa: BLE001
                    logger.warning("close MCP %s error: %s", name, e)
                if c in self.mcp_clients:
                    self.mcp_clients.remove(c)
                stopped = True
        removed_tools = 0
        if self.registry is not None:
            removed_tools = self.registry.remove_by_mcp(name)
        if (stopped or removed_tools) and self.retriever is not None:
            self.retriever.mark_dirty()
        return stopped or removed_tools > 0

    async def delete_mcp(self, name: str) -> dict:
        await self.stop_mcp(name)
        if self.mcp_config_path:
            cfg_path = str(self.mcp_config_path)
            raw_servers = [
                s for s in read_raw_mcp_config(cfg_path) if s.get("name") != name
            ]
            save_raw_mcp_config(cfg_path, raw_servers)
        return {"deleted": True, "name": name}

    # -------------------------------------------------------------- allowlist
    def get_effective_allowlist(self) -> list[str]:
        if self.registry is not None and hasattr(self.registry, "get_allow_risky"):
            return sorted(self.registry.get_allow_risky())
        return sorted(self.allowlist)

    def update_allowlist(
        self, names: set[str] | list[str], actor: str = "web-admin"
    ) -> list[str]:
        clean = {str(x).strip() for x in (names or []) if str(x).strip()}
        self.allowlist = set(clean)
        if self.registry is not None:
            self.registry.set_allow_risky(self.allowlist)
        if self.allowlist_path:
            try:
                p = Path(self.allowlist_path)
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = p.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(sorted(self.allowlist)), encoding="utf-8")
                os.replace(tmp, p)
            except Exception:  # noqa: BLE001
                pass
        if self.permission is not None:
            self.permission.record_audit(
                actor, "allowlist", "global", f"count={len(self.allowlist)}"
            )
        return sorted(self.allowlist)

    # --------------------------------------------------------- runtime config
    async def update_runtime_config(
        self,
        body: dict,
        auth_tokens: dict[str, float] | None = None,
    ) -> dict:
        s = self.settings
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

        data_dir = Path(self.data_dir) if self.data_dir else Path(s.db_path).parent
        cfg_file = data_dir / "runtime_config.json"
        saved: dict[str, Any] = {}
        if cfg_file.exists():
            try:
                saved = json.loads(cfg_file.read_text(encoding="utf-8")) or {}
            except Exception:  # noqa: BLE001
                saved = {}

        for k in editable:
            if k in body and body[k] is not None:
                val = int(body[k]) if k == "max_steps" else str(body[k])
                setattr(s, k, val)
                saved[k] = val

        old_admin_pw = getattr(s, "admin_password", "")
        password_changed = False
        for k in secret_editable:
            if k in body and body[k] is not None:
                val = body[k].strip() if isinstance(body[k], str) else str(body[k])
                if k == "admin_password" and val != old_admin_pw:
                    password_changed = True
                setattr(s, k, val)
                saved[k] = val

        if password_changed and auth_tokens is not None:
            auth_tokens.clear()

        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = cfg_file.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(tmp, cfg_file)

        # 实时同步至各运行时子模块
        if self.provider is not None:
            self.reload_providers()
        if self.client is not None and (
            "snowluma_http_url" in body or "snowluma_ws_url" in body
        ):
            new_http = str(s.snowluma_http_url).rstrip("/")
            if new_http != self.client.http_url:
                self.client.http_url = new_http
                try:
                    await self.client._http.aclose()
                except Exception:  # noqa: BLE001
                    pass
                headers = {}
                if getattr(self.client, "http_token", ""):
                    headers["Authorization"] = f"Bearer {self.client.http_token}"
                self.client._http = httpx.AsyncClient(
                    base_url=new_http, headers=headers, timeout=30.0
                )
            self.client.ws_url = s.snowluma_ws_url
        if self.scheduler is not None and "timezone" in body:
            self.scheduler.timezone = s.timezone
        if (
            self.registry is not None
            and "tavily_api_key" in body
            and body["tavily_api_key"] is not None
        ):
            self.registry.add(web_search_tool(s.tavily_api_key))

        return {"ok": True, "persisted": True, "password_changed": password_changed}
