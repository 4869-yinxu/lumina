from __future__ import annotations

from lumina.agent.rvc_svc import RvcSvcManager
from lumina.tools.registry import Tool

_manager: RvcSvcManager | None = None
_client = None


def _get_manager(data_dir: str = "data") -> RvcSvcManager:
    global _manager
    if _manager is None:
        _manager = RvcSvcManager(data_dir)
    return _manager


class Plugin:
    def register(self, registry, context: dict | None = None):
        global _client
        ctx = context or {}
        _client = ctx.get("client")
        mgr = ctx.get("rvc_svc") or _get_manager(ctx.get("data_dir", "data"))
        global _manager
        _manager = mgr

        registry.add(self._search_song_tool(mgr))
        registry.add(self._list_models_tool(mgr))
        registry.add(self._sing_cover_tool(mgr))

    def _search_song_tool(self, mgr: RvcSvcManager) -> Tool:
        async def run(arguments: dict, context: dict | None = None) -> dict:
            keyword = arguments.get("keyword", "")
            limit = int(arguments.get("limit", 5))
            try:
                songs = await mgr.search_songs(keyword, limit=limit)
                return {"songs": songs}
            except Exception as e:  # noqa: BLE001
                return {"error": f"搜歌失败: {e}"}

        return Tool(
            name="search_song",
            description="在网易云音乐搜索歌曲，返回歌曲 ID、歌名、歌手和时长，用于 AI 翻唱或点歌。",
            parameters={
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "歌名或歌手关键词"},
                    "limit": {"type": "integer", "description": "返回数量，默认 5"},
                },
                "required": ["keyword"],
            },
            risk="safe",
            category="娱乐",
            run_func=run,
        )

    def _list_models_tool(self, mgr: RvcSvcManager) -> Tool:
        async def run(arguments: dict, context: dict | None = None) -> dict:
            api_type = arguments.get("api_type", "rvc")
            if arguments.get("refresh"):
                try:
                    models = await mgr.refresh_models(api_type)
                    return {"api_type": api_type, "models": models, "refreshed": True}
                except Exception as e:  # noqa: BLE001
                    return {"error": f"刷新模型失败: {e}"}
            return {"api_type": api_type, "models": mgr.list_models(api_type)}

        return Tool(
            name="list_rvc_svc_models",
            description="列出可用的 RVC 或 SVC 翻唱音色模型列表，可选 refresh=true 从推理后端刷新。",
            parameters={
                "type": "object",
                "properties": {
                    "api_type": {"type": "string", "description": "rvc 或 svc"},
                    "refresh": {"type": "boolean", "description": "是否从后端刷新模型"},
                },
                "required": [],
            },
            risk="safe",
            category="娱乐",
            run_func=run,
        )

    def _sing_cover_tool(self, mgr: RvcSvcManager) -> Tool:
        async def run(arguments: dict, context: dict | None = None) -> dict:
            song_id = arguments.get("song_id")
            song_name = arguments.get("song_name", "")
            api_type = arguments.get("api_type", "rvc")
            model_name = arguments.get("model_name", "")
            key_shift = int(arguments.get("key_shift", 0))

            if not song_id and song_name:
                songs = await mgr.search_songs(song_name, limit=1)
                if not songs:
                    return {"error": f"没找到歌曲「{song_name}」"}
                song_id = songs[0]["id"]
                song_name = songs[0]["name"]

            if not model_name:
                models = mgr.list_models(api_type)
                if not models:
                    return {"error": f"当前没有可用的 {api_type.upper()} 模型，请先刷新模型列表"}
                model_name = models[0]["name"]

            res = await mgr.run_cover_sync(
                song_id=song_id,
                song_name=song_name,
                model_name=model_name,
                api_type=api_type,
                key_shift=key_shift,
            )
            if res.get("status") != "done":
                return {"error": res.get("error", "翻唱失败"), "task": res}

            ctx = context or {}
            audio_path = res.get("audio_path", "")
            if _client and audio_path:
                seg = [{"type": "record", "data": {"file": f"file://{audio_path}"}}]
                if ctx.get("group_id"):
                    await _client.call_action(
                        "send_group_msg", {"group_id": ctx["group_id"], "message": seg}
                    )
                elif ctx.get("user_id"):
                    await _client.call_action(
                        "send_private_msg", {"user_id": ctx["user_id"], "message": seg}
                    )
            return {
                "ok": True,
                "task_id": res["id"],
                "song_name": res["song_name"],
                "model_name": model_name,
                "audio_file": res["audio_file"],
            }

        return Tool(
            name="sing_cover_song",
            description="使用 RVC/SVC 音色模型翻唱网易云歌曲，生成音频并在群聊/私聊发送语音。",
            parameters={
                "type": "object",
                "properties": {
                    "song_name": {"type": "string", "description": "歌曲名称"},
                    "song_id": {"type": "string", "description": "网易云歌曲 ID（可选）"},
                    "model_name": {"type": "string", "description": "音色模型文件名（可选，默认第一个）"},
                    "api_type": {"type": "string", "description": "rvc 或 svc，默认 rvc"},
                    "key_shift": {"type": "integer", "description": "升降调 -12 到 12，默认 0"},
                },
                "required": ["song_name"],
            },
            risk="safe",
            category="娱乐",
            run_func=run,
        )
