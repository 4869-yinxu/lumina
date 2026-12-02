from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from lumina.tools.registry import Tool

# 级别数值：越高权限越大
LEVELS = {"user": 0, "vip": 1, "svip": 2, "developer": 3}


class PermissionStore:
    def __init__(self, path: str):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.data: dict = {
            "developer": [],
            "svip": [],
            "vip": [],
            "group_policies": {},
            "user_policies": {},
            "audit_log": [],
        }
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.data.update(loaded)
            except Exception:  # noqa: BLE001
                pass
        for k in ("developer", "svip", "vip", "audit_log"):
            self.data.setdefault(k, [])
        for k in ("group_policies", "user_policies"):
            self.data.setdefault(k, {})

    def _save(self):
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            tmp.replace(self.path)

    def _audit(self, actor: str, action: str, target: str = "", detail: str = "") -> None:
        log = self.data.setdefault("audit_log", [])
        log.insert(
            0,
            {
                "ts": int(time.time()),
                "actor": str(actor or "system"),
                "action": action,
                "target": str(target),
                "detail": detail,
            },
        )
        del log[200:]

    def get_level(self, user_id) -> str:
        uid = str(user_id)
        for level in ("developer", "svip", "vip"):
            if uid in [str(u) for u in self.data.get(level, [])]:
                return level
        return "user"

    def grant(self, user_id, level: str, actor: str = "system") -> dict:
        if level not in LEVELS or level == "user":
            return {"error": "level 只能是 developer/svip/vip"}
        uid = str(user_id).strip()
        if not uid:
            return {"error": "user_id 不能为空"}
        for lv in ("developer", "svip", "vip"):
            self.data[lv] = [u for u in self.data[lv] if str(u) != uid]
        self.data[level].append(uid)
        self._audit(actor, "grant", uid, f"level={level}")
        self._save()
        return {"granted": True, "user_id": uid, "level": level}

    def revoke(self, user_id, actor: str = "system") -> dict:
        uid = str(user_id).strip()
        if not uid:
            return {"error": "user_id 不能为空"}
        old_level = self.get_level(uid)
        for lv in ("developer", "svip", "vip"):
            self.data[lv] = [u for u in self.data[lv] if str(u) != uid]
        self._audit(actor, "revoke", uid, f"from={old_level}")
        self._save()
        return {"revoked": True, "user_id": uid}

    def list_permissions(self) -> dict:
        return {k: list(self.data.get(k, [])) for k in ("developer", "svip", "vip")}

    def set_group_policy(
        self,
        group_id,
        disabled_tools: list[str] | None = None,
        allowed_risky: list[str] | None = None,
        actor: str = "web",
    ) -> dict:
        gid = str(group_id).strip()
        if not gid:
            return {"error": "group_id 不能为空"}
        gp = self.data.setdefault("group_policies", {})
        cur = gp.setdefault(gid, {"disabled_tools": [], "allowed_risky": []})
        if disabled_tools is not None:
            cur["disabled_tools"] = sorted({str(t).strip() for t in disabled_tools if str(t).strip()})
        if allowed_risky is not None:
            cur["allowed_risky"] = sorted({str(t).strip() for t in allowed_risky if str(t).strip()})
        self._audit(
            actor,
            "group_policy",
            f"group:{gid}",
            f"disabled={len(cur['disabled_tools'])}, allowed_risky={len(cur['allowed_risky'])}",
        )
        self._save()
        return {"ok": True, "group_id": gid, "policy": cur}

    def delete_group_policy(self, group_id, actor: str = "web") -> dict:
        gid = str(group_id).strip()
        self.data.setdefault("group_policies", {}).pop(gid, None)
        self._audit(actor, "delete_group_policy", f"group:{gid}")
        self._save()
        return {"deleted": True, "group_id": gid}

    def set_user_policy(
        self,
        user_id,
        allowed_tools: list[str] | None = None,
        denied_tools: list[str] | None = None,
        actor: str = "web",
    ) -> dict:
        uid = str(user_id).strip()
        if not uid:
            return {"error": "user_id 不能为空"}
        up = self.data.setdefault("user_policies", {})
        cur = up.setdefault(uid, {"allowed_tools": [], "denied_tools": []})
        if allowed_tools is not None:
            cur["allowed_tools"] = sorted({str(t).strip() for t in allowed_tools if str(t).strip()})
        if denied_tools is not None:
            cur["denied_tools"] = sorted({str(t).strip() for t in denied_tools if str(t).strip()})
        self._audit(
            actor,
            "user_policy",
            f"user:{uid}",
            f"allowed={len(cur['allowed_tools'])}, denied={len(cur['denied_tools'])}",
        )
        self._save()
        return {"ok": True, "user_id": uid, "policy": cur}

    def delete_user_policy(self, user_id, actor: str = "web") -> dict:
        uid = str(user_id).strip()
        self.data.setdefault("user_policies", {}).pop(uid, None)
        self._audit(actor, "delete_user_policy", f"user:{uid}")
        self._save()
        return {"deleted": True, "user_id": uid}

    def list_all(self) -> dict:
        return {
            "permissions": self.list_permissions(),
            "group_policies": dict(self.data.get("group_policies", {})),
            "user_policies": dict(self.data.get("user_policies", {})),
            "audit_log": list(self.data.get("audit_log", [])),
        }

    def record_audit(self, actor: str, action: str, target: str = "", detail: str = "") -> None:
        self._audit(actor, action, target, detail)
        self._save()

    def check_tool_acl(
        self,
        tool_name: str,
        risk: str,
        level: str,
        user_id=None,
        group_id=None,
        global_allow_risky: set[str] | None = None,
    ) -> bool:
        if risk == "forbidden":
            return False
        rank = LEVELS.get(level, 0)
        if rank >= LEVELS["developer"]:
            return True

        uid = str(user_id) if user_id is not None else ""
        gid = str(group_id) if group_id is not None else ""
        user_pol = (self.data.get("user_policies") or {}).get(uid, {}) if uid else {}
        group_pol = (self.data.get("group_policies") or {}).get(gid, {}) if gid else {}

        if tool_name in (user_pol.get("denied_tools") or []):
            return False
        if tool_name in (group_pol.get("disabled_tools") or []):
            return False

        if risk == "developer":
            return False
        if risk == "admin":
            return rank >= LEVELS["svip"]
        if risk == "risky":
            if tool_name in (user_pol.get("allowed_tools") or []):
                return True
            if rank >= LEVELS["vip"]:
                if tool_name in (global_allow_risky or set()):
                    return True
                if tool_name in (group_pol.get("allowed_risky") or []):
                    return True
            return False
        if risk == "safe":
            return True
        return False


def list_permissions_tool(store: PermissionStore) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        return {"permissions": store.list_permissions()}

    return Tool(
        name="list_permissions",
        description="列出各级别用户名单。",
        parameters={"type": "object", "properties": {}, "required": []},
        risk="admin",
        category="权限",
        run_func=run,
    )


def grant_permission_tool(store: PermissionStore) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        ctx = context or {}
        if ctx.get("level") != "developer":
            return {"error": "权限不足：仅最高权限者（developer）可以授予或调整权限"}
        user_id = arguments.get("user_id")
        level = arguments.get("level", "")
        if not user_id:
            user_id = ctx.get("user_id")
        return store.grant(user_id, level, actor=str(ctx.get("user_id", "agent")))

    return Tool(
        name="grant_permission",
        description="授予/调整某用户的权限级别（developer/svip/vip）。仅最高权限者可用。",
        parameters={
            "type": "object",
            "properties": {
                "user_id": {"type": "integer", "description": "要授权的 QQ 号"},
                "level": {"type": "string", "description": "developer / svip / vip"},
            },
            "required": ["level"],
        },
        risk="developer",
        category="权限",
        run_func=run,
    )


def revoke_permission_tool(store: PermissionStore) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        ctx = context or {}
        if ctx.get("level") != "developer":
            return {"error": "权限不足：仅最高权限者（developer）可以撤销权限"}
        user_id = arguments.get("user_id")
        if not user_id:
            user_id = ctx.get("user_id")
        if str(user_id) == str(ctx.get("user_id")):
            return {"error": "禁止撤销自己的开发者权限"}
        return store.revoke(user_id, actor=str(ctx.get("user_id", "agent")))

    return Tool(
        name="revoke_permission",
        description="取消某用户的权限（降回普通用户）。仅最高权限者可用。",
        parameters={
            "type": "object",
            "properties": {
                "user_id": {"type": "integer", "description": "要取消权限的 QQ 号"},
            },
            "required": ["user_id"],
        },
        risk="developer",
        category="权限",
        run_func=run,
    )


def set_risky_permission_tool(registry, allowlist_path, store: PermissionStore | None = None) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        ctx = context or {}
        if ctx.get("level") != "developer":
            return {"error": "权限不足：仅最高权限者（developer）可以修改风险工具白名单"}
        names = arguments.get("names", []) or []
        enabled = arguments.get("enabled", True)
        current = registry.get_allow_risky()
        for n in names:
            if enabled:
                current.add(n)
            else:
                current.discard(n)
        registry.set_allow_risky(current)
        try:
            Path(allowlist_path).write_text(
                json.dumps(sorted(current)), encoding="utf-8"
            )
        except Exception:  # noqa: BLE001
            pass
        if store is not None:
            store.record_audit(
                str(ctx.get("user_id", "agent")),
                "allowlist",
                ",".join(names),
                f"enabled={enabled}",
            )
        return {"ok": True, "allow_risky": sorted(current)}

    return Tool(
        name="set_risky_permission",
        description=(
            "开启或关闭某些 risky 工具的权限（加入/移出白名单）。"
            "names 是工具名列表；enabled=true 开启、false 关闭。仅最高权限者可用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "names": {"type": "array", "items": {"type": "string"}, "description": "工具名列表，如 ['set_group_name','set_qq_avatar']"},
                "enabled": {"type": "boolean", "description": "true 开启、false 关闭"},
            },
            "required": ["names"],
        },
        risk="developer",
        category="权限",
        run_func=run,
    )
