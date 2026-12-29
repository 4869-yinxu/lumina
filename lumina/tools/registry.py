from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable

from lumina.onebot.schema import ActionSchema

_LEVEL_RANK = {"user": 0, "vip": 1, "svip": 2, "developer": 3}


def action_parameters(action: ActionSchema) -> dict:
    properties = {
        p.name: {"type": p.type, "description": p.description} for p in action.params
    }
    required = [p.name for p in action.params if p.required]
    return {"type": "object", "properties": properties, "required": required}


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    risk: str = "safe"  # safe / risky / admin / developer（forbidden 不加载）
    category: str = ""
    run_func: Callable[[dict, dict], Awaitable[dict]] | None = None
    action_name: str | None = None
    source: str = "local"  # local / remote（SnowLuma 动作）/ mcp（外部进程）
    allowed_groups: set[str] | None = None
    mcp_server: str | None = None
    plugin_name: str | None = None
    enabled: bool = True

    def to_openai(self) -> dict:
        prefix = {
            "remote": "[远程动作，可能失败] ",
            "mcp": "[外部MCP，可能失败] ",
        }.get(self.source, "")
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": prefix + self.description,
                "parameters": self.parameters,
            },
        }

    async def run(self, arguments: dict, client, context: dict | None = None) -> dict:
        if self.run_func is not None:
            return await self.run_func(arguments, context or {})
        return await client.call_action(self.action_name or self.name, arguments)


def action_to_tool(action: ActionSchema) -> Tool:
    return Tool(
        name=action.name,
        description=action.description,
        parameters=action_parameters(action),
        risk=action.risk,
        category=action.category,
        action_name=action.name,
        source="remote",
    )


class ToolRegistry:
    def __init__(
        self,
        actions: list[ActionSchema],
        allow_risky: set[str] | None = None,
        permission_store=None,
    ):
        self._by_name: dict[str, Tool] = {}
        self._allow_risky = set(allow_risky or set())
        self._permission_store = permission_store
        self._listeners: list[Callable[[], None]] = []
        for a in actions:
            if a.risk == "forbidden":
                continue
            self._by_name[a.name] = action_to_tool(a)

    def add_change_listener(self, cb: Callable[[], None]) -> None:
        self._listeners.append(cb)

    def _notify_changed(self) -> None:
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:  # noqa: BLE001
                pass

    def set_permission_store(self, store) -> None:
        self._permission_store = store

    def add(self, tool: Tool) -> None:
        self._by_name[tool.name] = tool
        self._notify_changed()

    def remove(self, name: str) -> bool:
        removed = self._by_name.pop(name, None) is not None
        if removed:
            self._notify_changed()
        return removed

    def remove_by_mcp(self, server_name: str) -> int:
        prefix = f"mcp_{server_name}_"
        targets = [
            name
            for name, t in self._by_name.items()
            if t.mcp_server == server_name
            or (t.mcp_server is None and name.startswith(prefix))
        ]
        for name in targets:
            self._by_name.pop(name, None)
        if targets:
            self._notify_changed()
        return len(targets)

    def remove_by_plugin(self, plugin_name: str) -> int:
        targets = [
            name for name, t in self._by_name.items() if t.plugin_name == plugin_name
        ]
        for name in targets:
            self._by_name.pop(name, None)
        if targets:
            self._notify_changed()
        return len(targets)

    def set_plugin_enabled(self, plugin_name: str, enabled: bool) -> int:
        count = 0
        for t in self._by_name.values():
            if t.plugin_name == plugin_name and t.enabled != enabled:
                t.enabled = enabled
                count += 1
        if count:
            self._notify_changed()
        return count

    def set_allow_risky(self, names: set[str]) -> None:
        self._allow_risky = set(names)

    def get_allow_risky(self) -> set[str]:
        return set(self._allow_risky)

    def _within_workspace_scope(self, tool: Tool, context: dict | None) -> bool:
        if not tool.enabled:
            return False
        if tool.allowed_groups:
            if not context:
                return False
            gid = str(
                context.get("group_id")
                or context.get("workspace_group_id")
                or ""
            )
            if gid not in tool.allowed_groups:
                return False
        if context is not None and tool.mcp_server:
            ws_mcps = context.get("workspace_mcp_servers")
            if ws_mcps is not None and tool.mcp_server not in ws_mcps:
                return False
        return True

    def _enabled(
        self, tool: Tool, level: str = "developer", context: dict | None = None
    ) -> bool:
        # 群工作区边界优先于用户等级（防止专属业务 MCP 如 lark 跨群泄露，哪怕发言者是 developer）
        if not self._within_workspace_scope(tool, context):
            return False
        if self._permission_store is not None and context is not None:
            return self._permission_store.check_tool_acl(
                tool.name,
                tool.risk,
                level,
                user_id=context.get("user_id"),
                group_id=context.get("group_id"),
                global_allow_risky=self._allow_risky,
            )
        rank = _LEVEL_RANK.get(level, 0)
        if tool.risk == "safe":
            return True
        if tool.risk == "risky":
            return rank >= _LEVEL_RANK["vip"] and tool.name in self._allow_risky
        if tool.risk == "admin":
            return rank >= _LEVEL_RANK["svip"]
        if tool.risk == "developer":
            return rank >= _LEVEL_RANK["developer"]
        return False

    def all_tools(self) -> list[Tool]:
        return list(self._by_name.values())

    def enabled_tools(
        self, level: str = "developer", context: dict | None = None
    ) -> list[Tool]:
        return [
            t for t in self._by_name.values() if self._enabled(t, level, context)
        ]

    def openai_tools(
        self, level: str = "developer", context: dict | None = None
    ) -> list[dict]:
        return [t.to_openai() for t in self.enabled_tools(level, context)]

    def openai_tools_for(
        self, names: set[str], level: str = "developer", context: dict | None = None
    ) -> list[dict]:
        return [
            t.to_openai()
            for t in self._by_name.values()
            if t.name in names and self._enabled(t, level, context)
        ]

    def search(
        self,
        query: str = "",
        category: str = "",
        level: str = "developer",
        context: dict | None = None,
    ) -> list[Tool]:
        q = (query or "").strip().lower()
        cat = (category or "").strip()
        out = []
        for t in self.enabled_tools(level, context):
            if cat and t.category != cat:
                continue
            if q and q not in t.name.lower() and q not in t.description.lower():
                continue
            out.append(t)
        return out

    def get(
        self, name: str, level: str = "developer", context: dict | None = None
    ) -> Tool | None:
        tool = self._by_name.get(name)
        if tool is None or not self._enabled(tool, level, context):
            return None
        return tool
