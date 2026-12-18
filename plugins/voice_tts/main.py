from __future__ import annotations

import base64

from lumina.agent.voice_tts import VoiceTtsManager
from lumina.tools.registry import Tool

_manager: VoiceTtsManager | None = None
_client = None


def _get_manager(data_dir: str = "data") -> VoiceTtsManager:
    global _manager
    if _manager is None:
        _manager = VoiceTtsManager(data_dir)
    return _manager


async def _send_voice(context: dict | None, audio_bytes: bytes) -> bool:
    if not _client or not context:
        return False
    b64 = base64.b64encode(audio_bytes).decode("ascii")
    seg = [{"type": "record", "data": {"file": f"base64://{b64}"}}]
    if context.get("group_id"):
        await _client.call_action("send_group_msg", {"group_id": context["group_id"], "message": seg})
        return True
    if context.get("user_id"):
        await _client.call_action("send_private_msg", {"user_id": context["user_id"], "message": seg})
        return True
    return False


class Plugin:
    def register(self, registry, context: dict | None = None):
        global _client, _manager
        ctx = context or {}
        _client = ctx.get("client")
        _manager = ctx.get("voice_tts") or _get_manager(ctx.get("data_dir", "data"))

        registry.add(self._list_voices_tool(_manager))
        registry.add(self._speak_tool(_manager))

    def _list_voices_tool(self, mgr: VoiceTtsManager) -> Tool:
        async def run(arguments: dict, context: dict | None = None) -> dict:
            return {"voices": mgr.list_voices(), "current_engine": mgr.get_config().get("engine")}

        return Tool(
            name="list_tts_voices",
            description="列出可用的 18 个轻量离线预设语音音色（德丽莎/刻晴/布洛妮娅/华言等）及当前语音引擎。",
            parameters={"type": "object", "properties": {}, "required": []},
            risk="safe",
            category="娱乐",
            run_func=run,
        )

    def _speak_tool(self, mgr: VoiceTtsManager) -> Tool:
        async def run(arguments: dict, context: dict | None = None) -> dict:
            text = (arguments.get("text") or "").strip()
            voice = (arguments.get("voice") or "").strip()
            speed = arguments.get("speed")
            try:
                wav = await mgr.synthesize(text, mode="talk", speed=speed, voice=voice)
                sent = await _send_voice(context, wav)
                return {"ok": True, "bytes": len(wav), "sent": sent, "text": text, "voice": voice or mgr.get_config().get("sherpa_model")}
            except Exception as e:  # noqa: BLE001
                return {"error": f"语音合成失败: {e}"}

        return Tool(
            name="speak_voice",
            description="使用机器人语音引擎（18个免样本预设音色如德丽莎/刻晴/华言，或 GPT-SoVITS 大肥鱼克隆音色）合成为语音并在 QQ 发送。",
            parameters={
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "要说出的中文/英文文本内容"},
                    "voice": {"type": "string", "description": "可选音色名（如 theresa/keqing/bronya/melo-zh/huayan/cantonese 等）"},
                    "speed": {"type": "number", "description": "语速倍率 0.5~2.0，默认 1.0"},
                },
                "required": ["text"],
            },
            risk="safe",
            category="娱乐",
            run_func=run,
        )
