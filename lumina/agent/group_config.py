from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from lumina.tools.registry import Tool

DEFAULT_REPLY_MODE = "mention_only"
StyleMode = Literal["casual", "assistant"]


@dataclass
class WorkspaceProfile:
    group_id: str
    enabled: bool = True
    reply_mode: str = DEFAULT_REPLY_MODE
    style_mode: StyleMode = "casual"
    provider_id: str | None = None
    fallback_providers: list[str] = field(default_factory=list)
    persona_id: str | None = None
    enabled_mcp_servers: list[str] | None = None
    enabled_skills: list[str] | None = None
    kb_namespaces: list[str] | None = None
    inject_memes: bool = True
    inject_cross_group_profile: bool = True

    def to_dict(self) -> dict:
        return {
            "group_id": self.group_id,
            "enabled": self.enabled,
            "reply_mode": self.reply_mode,
            "style_mode": self.style_mode,
            "provider_id": self.provider_id,
            "fallback_providers": list(self.fallback_providers),
            "persona_id": self.persona_id,
            "enabled_mcp_servers": (
                list(self.enabled_mcp_servers)
                if self.enabled_mcp_servers is not None
                else None
            ),
            "enabled_skills": (
                list(self.enabled_skills) if self.enabled_skills is not None else None
            ),
            "kb_namespaces": (
                list(self.kb_namespaces) if self.kb_namespaces is not None else None
            ),
            "inject_memes": self.inject_memes,
            "inject_cross_group_profile": self.inject_cross_group_profile,
        }


class GroupConfig:
    def __init__(self, path: str):
        self.path = Path(path)
        self.data: dict[str, dict] = {}
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.data = loaded
            except Exception:  # noqa: BLE001
                self.data = {}

    def get_workspace(self, group_id: int | str | None) -> WorkspaceProfile:
        gid = str(group_id or "")
        raw = self.data.get(gid) or {}
        style_mode: StyleMode = (
            "assistant" if raw.get("style_mode") == "assistant" else "casual"
        )
        default_memes = style_mode == "casual"
        default_profile = style_mode == "casual"
        inject_memes = (
            bool(raw["inject_memes"])
            if "inject_memes" in raw and raw["inject_memes"] is not None
            else default_memes
        )
        inject_profile = (
            bool(raw["inject_cross_group_profile"])
            if "inject_cross_group_profile" in raw
            and raw["inject_cross_group_profile"] is not None
            else default_profile
        )
        fb = raw.get("fallback_providers")
        mcp_list = raw.get("enabled_mcp_servers")
        skill_list = raw.get("enabled_skills")
        kb_list = raw.get("kb_namespaces")
        return WorkspaceProfile(
            group_id=gid,
            enabled=bool(raw.get("enabled", True)),
            reply_mode=str(raw.get("reply_mode", DEFAULT_REPLY_MODE)),
            style_mode=style_mode,
            provider_id=(str(raw["provider_id"]).strip() or None)
            if raw.get("provider_id")
            else None,
            fallback_providers=[str(x) for x in fb if str(x).strip()]
            if isinstance(fb, list)
            else [],
            persona_id=(str(raw["persona_id"]).strip() or None)
            if raw.get("persona_id")
            else None,
            enabled_mcp_servers=[str(x) for x in mcp_list if str(x).strip()]
            if isinstance(mcp_list, list)
            else None,
            enabled_skills=[str(x) for x in skill_list if str(x).strip()]
            if isinstance(skill_list, list)
            else None,
            kb_namespaces=[str(x) for x in kb_list if str(x).strip()]
            if isinstance(kb_list, list)
            else None,
            inject_memes=inject_memes,
            inject_cross_group_profile=inject_profile,
        )

    def update_workspace(self, group_id: int | str, patch: dict) -> dict:
        gid = str(group_id)
        cur = dict(self.data.get(gid) or {})
        allowed_keys = {
            "enabled",
            "reply_mode",
            "style_mode",
            "provider_id",
            "fallback_providers",
            "persona_id",
            "enabled_mcp_servers",
            "enabled_skills",
            "kb_namespaces",
            "inject_memes",
            "inject_cross_group_profile",
        }
        for k, v in (patch or {}).items():
            if k not in allowed_keys:
                continue
            if k == "reply_mode" and v not in ("mention_only", "all"):
                continue
            if k == "style_mode" and v not in ("casual", "assistant"):
                continue
            cur[k] = v
        cur.setdefault("reply_mode", DEFAULT_REPLY_MODE)
        self.data[gid] = cur
        self._save()
        return {"ok": True, **self.get_workspace(gid).to_dict()}

    def reply_mode(self, group_id) -> str:
        return self.get_workspace(group_id).reply_mode

    def set_reply_mode(self, group_id, mode: str) -> dict:
        return self.update_workspace(group_id, {"reply_mode": mode})

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(tmp, self.path)


def set_group_config_tool(config: GroupConfig) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        gid = (context or {}).get("group_id")
        if not gid:
            return {"error": "只能在群里设置"}
        mode = arguments.get("reply_mode")
        style = arguments.get("style_mode")
        patch: dict = {}
        if mode is not None:
            if mode not in ("mention_only", "all"):
                return {"error": "reply_mode 只能是 mention_only 或 all"}
            patch["reply_mode"] = mode
        if style is not None:
            if style not in ("casual", "assistant"):
                return {"error": "style_mode 只能是 casual 或 assistant"}
            patch["style_mode"] = style
        if not patch:
            return {"error": "请指定要修改的配置项（如 reply_mode）"}
        return config.update_workspace(gid, patch)

    return Tool(
        name="set_group_config",
        description=(
            "修改本群的行为工作区配置。reply_mode='mention_only' 表示群里只有@机器人才回复，"
            "'all' 表示所有消息都回复；style_mode='casual' 为闲聊群友模式，'assistant' 为专业助手模式。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "reply_mode": {"type": "string", "description": "mention_only 或 all"},
                "style_mode": {"type": "string", "description": "可选：casual 或 assistant"},
            },
            "required": [],
        },
        risk="admin",
        category="配置",
        run_func=run,
    )
