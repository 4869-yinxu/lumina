import base64

import httpx
import pytest

from lumina.agent.plugins import PluginManager
from lumina.agent.sherpa_tts import SHERPA_MODELS, resolve_sherpa_model_id, to_wav_bytes
from lumina.agent.voice_tts import VoiceTtsManager
from lumina.config import Settings
from lumina.tools.registry import ToolRegistry
from lumina.web import AUTH_TOKENS, app, state


class _FakeClient:
    def __init__(self):
        self.calls = []

    async def call_action(self, action, params):
        self.calls.append((action, params))
        return {"ok": True}


@pytest.mark.asyncio
async def test_voice_tts_plugin_and_web_api(tmp_path, monkeypatch):
    assert len(SHERPA_MODELS) == 18
    assert resolve_sherpa_model_id("刻晴") == "keqing"
    assert resolve_sherpa_model_id("华言") == "huayan"
    wav_sample = to_wav_bytes([0.0, 0.5, -0.5, 0.0], 22050)
    assert wav_sample[:4] == b"RIFF" and wav_sample[8:12] == b"WAVE"

    mgr = VoiceTtsManager(tmp_path)
    mgr.update_config(
        {
            "engine": "sherpa",
            "sherpa_model": "theresa",
            "api_url": "http://127.0.0.1:9880",
            "ref_audio_path": "/refs/default.wav",
            "prompt_text": "你好我是大肥鱼",
            "sing_ref_audio_path": "/refs/sing.wav",
            "sing_prompt_text": "啦啦啦清唱测试",
        }
    )

    fake_wav = b"RIFF" + b"\x00" * 600
    captured = []

    async def fake_synth(text, *, mode="talk", speed=None, voice=""):
        captured.append((text, mode, speed, voice))
        return fake_wav

    monkeypatch.setattr(mgr, "synthesize", fake_synth)

    fake_client = _FakeClient()
    reg = ToolRegistry([])
    pm = PluginManager(["/Users/a4869/project/ai-bot/lumina/plugins"])
    pm.load(reg, context={"client": fake_client, "voice_tts": mgr, "data_dir": str(tmp_path)})

    list_tool = reg.get("list_tts_voices", "user")
    speak_tool = reg.get("speak_voice", "user")
    assert list_tool is not None and speak_tool is not None

    voices_res = await list_tool.run({}, None, {"level": "user"})
    assert len(voices_res["voices"]) == 18

    r1 = await speak_tool.run({"text": "今晚一起吃夜宵吗"}, None, {"group_id": 1001, "level": "user"})
    assert r1["ok"] is True and r1["sent"] is True
    assert captured[-1][1] == "talk"

    expected_b64 = base64.b64encode(fake_wav).decode("ascii")
    assert fake_client.calls[0][0] == "send_group_msg"
    assert fake_client.calls[0][1]["message"][0]["data"]["file"] == f"base64://{expected_b64}"

    # Web API check
    old_tts = state.tts
    old_settings = state.settings
    state.tts = mgr
    state.settings = Settings(admin_password="pw", _env_file=None)
    AUTH_TOKENS["t-tts"] = 9999999999.0
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as hc:
            res = await hc.post(
                "/api/tts/test",
                headers={"Authorization": "Bearer t-tts"},
                json={"text": "测试", "mode": "talk"},
            )
            assert res.status_code == 200
            assert res.json()["audio_base64"] == expected_b64
    finally:
        state.tts = old_tts
        state.settings = old_settings
        AUTH_TOKENS.pop("t-tts", None)
