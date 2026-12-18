import base64
import sys

import pytest

from lumina.agent.plugins import PluginManager
from lumina.tools.registry import ToolRegistry


class _FakeClient:
    def __init__(self):
        self.calls = []

    async def call_action(self, action, params):
        self.calls.append((action, params))
        return {"ok": True}


@pytest.mark.asyncio
async def test_music_plus_plugin_loads_and_plays(monkeypatch):
    fake_client = _FakeClient()
    reg = ToolRegistry([])
    pm = PluginManager(["/Users/a4869/project/ai-bot/lumina/plugins"])
    pm.load(reg, context={"client": fake_client})
    mp = sys.modules["lumina_plugin_music_plus"]

    assert reg.get("music_search", "user") is not None
    assert reg.get("music_lyrics", "user") is not None
    play_tool = reg.get("play_music", "user")
    assert play_tool is not None

    async def fake_search(kw, limit=5):
        return [
            {
                "source": "163",
                "id": "1901371647",
                "name": "孤勇者",
                "artists": "陈奕迅",
                "cover_url": "https://example.com/cover.jpg",
                "url": "https://music.163.com/song?id=1901371647",
            }
        ]

    async def fake_meta(sid):
        return {"lyrics": "爱你孤身走暗巷", "hot_comments": ["热评用户: 致敬英雄"]}

    async def fake_mp3(sid):
        return b"ID3-fake-mp3-data"

    monkeypatch.setattr(mp, "_search_netease", fake_search)
    monkeypatch.setattr(mp, "_fetch_163_lyrics_and_comments", fake_meta)
    monkeypatch.setattr(mp, "_fetch_playable_mp3_bytes", fake_mp3)

    res = await play_tool.run(
        {"song_name": "孤勇者", "mode": "auto"},
        None,
        {"group_id": 1078607099, "user_id": 2337302325, "level": "user"},
    )
    assert res["ok"] is True
    assert res["audio_sent"] is True
    assert len(fake_client.calls) == 2
    assert fake_client.calls[0][0] == "send_group_msg"
    assert fake_client.calls[1][1]["message"][0]["type"] == "record"
    expected_b64 = base64.b64encode(b"ID3-fake-mp3-data").decode("ascii")
    assert fake_client.calls[1][1]["message"][0]["data"]["file"] == f"base64://{expected_b64}"
