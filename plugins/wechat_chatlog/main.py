from __future__ import annotations

from lumina.agent.wechat_bridge import WeChatBridgeManager
from lumina.tools.registry import Tool

_bridge: WeChatBridgeManager | None = None
_permission_store = None


def _verify_owner_and_audit(
    context: dict | None,
    tool_name: str,
    target: str = "",
) -> str | None:
    """Four-layer owner-only verification + audit log."""
    ctx = context or {}
    if ctx.get("level") != "developer":
        return "权限拒绝：微信记录工具仅限最高权限者（owner / developer）使用"

    is_web = bool(ctx.get("is_web"))
    uid = ctx.get("user_id")
    if not is_web:
        if _permission_store is None or _permission_store.get_level(uid) != "developer":
            return "权限拒绝：发送者 QQ 未在 developer 授权名单中"
        if "trigger_text" in ctx and not str(ctx.get("trigger_text") or "").strip():
            return "权限拒绝：缺少有效的本轮 owner 触发指令"

    if _permission_store is not None:
        actor = "web-admin" if is_web else str(uid or "developer")
        _permission_store.record_audit(
            actor,
            tool_name,
            target or "wechat",
            f"scope={ctx.get('scope', 'direct')}",
        )
    return None


class Plugin:
    def register(self, registry, context: dict | None = None):
        global _bridge, _permission_store
        ctx = context or {}
        _permission_store = ctx.get("permission_store")
        _bridge = ctx.get("wechat_bridge") or WeChatBridgeManager(
            ctx.get("data_dir", "data")
        )

        registry.add(self._find_chat_tool(_bridge))
        registry.add(self._summarize_tool(_bridge))
        registry.add(self._search_tool(_bridge))
        registry.add(self._parse_media_tool(_bridge))

    def _find_chat_tool(self, bridge: WeChatBridgeManager) -> Tool:
        async def run(arguments: dict, context: dict | None = None) -> dict:
            q = arguments.get("query", "")
            err = _verify_owner_and_audit(context, "wechat_find_chat", q)
            if err:
                return {"error": err}
            return await bridge.find_chats(q, limit=int(arguments.get("limit", 10)))

        return Tool(
            name="wechat_find_chat",
            description="【仅 Owner 可用】按微信群名、联系人备注名或昵称模糊查找本地微信会话列表。",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "群名、备注名或昵称关键词（留空列出最近会话）"},
                    "limit": {"type": "integer", "description": "返回数量上限，默认 10"},
                },
                "required": [],
            },
            risk="developer",
            category="微信记录",
            run_func=run,
        )

    def _summarize_tool(self, bridge: WeChatBridgeManager) -> Tool:
        async def run(arguments: dict, context: dict | None = None) -> dict:
            target = arguments.get("target", "")
            err = _verify_owner_and_audit(context, "wechat_summarize_chat", target)
            if err:
                return {"error": err}
            return await bridge.summarize_chat(
                target=target,
                time_range=arguments.get("time_range", "today"),
                start_time=arguments.get("start_time", ""),
                end_time=arguments.get("end_time", ""),
                focus_query=arguments.get("focus_query", ""),
                limit=int(arguments.get("limit", 400)),
            )

        return Tool(
            name="wechat_summarize_chat",
            description=(
                "【仅 Owner 可用】读取并总结指定微信群或联系人的聊天记录，自动完成去噪、引用还原与话题分块，"
                "返回核心话题、关键结论与待办事项（Action Items）。适用问题如「XX群今天聊了什么」。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "微信群名、备注名、昵称或会话 ID"},
                    "time_range": {
                        "type": "string",
                        "description": "快捷时间范围：today（今天）、yesterday（昨天）、3d（近三天）、7d（近一周）",
                    },
                    "start_time": {"type": "string", "description": "可选自定义起始日期 YYYY-MM-DD"},
                    "end_time": {"type": "string", "description": "可选自定义结束日期 YYYY-MM-DD"},
                    "focus_query": {"type": "string", "description": "可选：重点关注的问题方向"},
                },
                "required": ["target"],
            },
            risk="developer",
            category="微信记录",
            run_func=run,
        )

    def _search_tool(self, bridge: WeChatBridgeManager) -> Tool:
        async def run(arguments: dict, context: dict | None = None) -> dict:
            kw = arguments.get("keyword", "")
            target = arguments.get("target", "")
            err = _verify_owner_and_audit(context, "wechat_search_messages", f"{target}:{kw}")
            if err:
                return {"error": err}
            return await bridge.search_messages(
                keyword=kw,
                target=target,
                time_range=arguments.get("time_range", ""),
                start_time=arguments.get("start_time", ""),
                end_time=arguments.get("end_time", ""),
                context_size=int(arguments.get("context_size", 3)),
            )

        return Tool(
            name="wechat_search_messages",
            description=(
                "【仅 Owner 可用】在微信聊天记录中精准搜索关键词，并自动附带命中消息前后 N 条上下文原话。"
                "适用问题如「上周谁发过服务器 IP / 报销截止日是什么时候」。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "要搜索的关键词"},
                    "target": {"type": "string", "description": "可选：限定某个微信群名或联系人备注名"},
                    "time_range": {"type": "string", "description": "可选：today / yesterday / 3d / 7d"},
                    "start_time": {"type": "string", "description": "可选起始日期 YYYY-MM-DD"},
                    "end_time": {"type": "string", "description": "可选结束日期 YYYY-MM-DD"},
                    "context_size": {"type": "integer", "description": "命中消息前后携带的上下文条数，默认 3"},
                },
                "required": ["keyword"],
            },
            risk="developer",
            category="微信记录",
            run_func=run,
        )

    def _parse_media_tool(self, bridge: WeChatBridgeManager) -> Tool:
        async def run(arguments: dict, context: dict | None = None) -> dict:
            target = str(arguments.get("file_path") or arguments.get("url") or arguments.get("message_id") or "")
            err = _verify_owner_and_audit(context, "wechat_parse_media", target)
            if err:
                return {"error": err}
            return await bridge.parse_media(
                message_id=arguments.get("message_id"),
                file_path=arguments.get("file_path", ""),
                url=arguments.get("url", ""),
                kind=arguments.get("kind", "auto"),
            )

        return Tool(
            name="wechat_parse_media",
            description=(
                "【仅 Owner 可用】按需解析微信消息中的 PDF/Word/PPT/Excel 文档、复杂图表图片（走 MinerU v4 VLM 高精度解析）"
                "或转写语音消息。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "message_id": {"type": "string", "description": "微信消息 ID（从总结或检索结果中获取）"},
                    "file_path": {"type": "string", "description": "可选：宿主机本地附件或图片路径"},
                    "url": {"type": "string", "description": "可选：在线文档或图片 URL"},
                    "kind": {"type": "string", "description": "auto / mineru / voice / ocr / file，默认 auto"},
                },
                "required": [],
            },
            risk="developer",
            category="微信记录",
            run_func=run,
        )
