import pytest

from lumina.agent.loop import Agent
from lumina.config import Settings
from lumina.llm.base import ChatMessage, ChatResponse, LLMProvider, ToolCall
from lumina.memory.store import MemoryStore
from lumina.onebot.events import MessageEvent
from lumina.onebot.schema import ActionSchema, ActionParam
from lumina.tools.registry import ToolRegistry


class FakeProvider(LLMProvider):
    def __init__(self, replies):
        self.replies = list(replies)
        self.messages = None

    async def complete(self, messages, tools, max_tokens=2048):
        self.messages = messages
        return self.replies.pop(0)


class FakeClient:
    def __init__(self, results=None):
        self.results = results or {}
        self.calls = []

    async def call_action(self, action, params):
        self.calls.append((action, params))
        r = self.results.get(action)
        if callable(r):
            return r(params)
        return r if r is not None else {}


def make_settings(tmp_path):
    return Settings(deepseek_api_key="k", db_path=str(tmp_path / "m.db"), _env_file=None)


@pytest.mark.asyncio
async def test_single_tool_call_flow(tmp_path):
    act = ActionSchema(
        "get_group_member_info",
        "群信息",
        "查成员",
        "safe",
        [
            ActionParam("group_id", "integer", "群", True),
            ActionParam("user_id", "integer", "人", True),
        ],
    )
    reg = ToolRegistry([act])
    provider = FakeProvider(
        [
            ChatResponse(
                ChatMessage(
                    "assistant",
                    "",
                    [ToolCall("c1", "get_group_member_info", {"group_id": 1, "user_id": 2})],
                ),
                "tool_calls",
            ),
            ChatResponse(ChatMessage("assistant", "成员叫小明"), "stop"),
        ]
    )
    client = FakeClient(
        {
            "get_group_info": {"group_name": "夜包子"},
            "get_group_member_info": {"nickname": "小明"},
        }
    )
    agent = Agent(provider, reg, client, MemoryStore(make_settings(tmp_path).db_path), make_settings(tmp_path))
    out = await agent.handle_message(
        MessageEvent("group", 2, 1, [], "查一下这个人", 1, sender_nickname="foodd")
    )
    assert out == "成员叫小明"
    assert ("get_group_member_info", {"group_id": 1, "user_id": 2}) in client.calls


@pytest.mark.asyncio
async def test_no_tool_reply(tmp_path):
    reg = ToolRegistry([])
    provider = FakeProvider([ChatResponse(ChatMessage("assistant", "你好"), "stop")])
    client = FakeClient({})
    agent = Agent(provider, reg, client, MemoryStore(make_settings(tmp_path).db_path), make_settings(tmp_path))
    out = await agent.handle_message(MessageEvent("private", 2, None, [], "你好", 1))
    assert out == "你好"


@pytest.mark.asyncio
async def test_group_message_labeled_with_sender(tmp_path):
    reg = ToolRegistry([])
    provider = FakeProvider([ChatResponse(ChatMessage("assistant", "ok"), "stop")])
    client = FakeClient({"get_group_info": {"group_name": "夜包子"}})
    settings = make_settings(tmp_path)
    memory = MemoryStore(settings.db_path)
    agent = Agent(provider, reg, client, memory, settings)
    await agent.handle_message(
        MessageEvent("group", 3023996221, 1078607099, [], "你是谁", 1, sender_nickname="foodd")
    )
    recent = await memory.recent("group:1078607099")
    assert recent[0].content == "[foodd] 你是谁"


@pytest.mark.asyncio
async def test_group_message_falls_back_to_user_id(tmp_path):
    reg = ToolRegistry([])
    provider = FakeProvider([ChatResponse(ChatMessage("assistant", "ok"), "stop")])
    client = FakeClient({"get_group_info": {"group_name": "夜包子"}})
    settings = make_settings(tmp_path)
    memory = MemoryStore(settings.db_path)
    agent = Agent(provider, reg, client, memory, settings)
    await agent.handle_message(MessageEvent("group", 3023996221, 1078607099, [], "你好", 1))
    recent = await memory.recent("group:1078607099")
    assert recent[0].content == "[3023996221] 你好"


@pytest.mark.asyncio
async def test_context_includes_group_name_and_sender(tmp_path):
    reg = ToolRegistry([])
    provider = FakeProvider([ChatResponse(ChatMessage("assistant", "ok"), "stop")])
    client = FakeClient({"get_group_info": {"group_name": "夜包子"}})
    settings = make_settings(tmp_path)
    agent = Agent(provider, reg, client, MemoryStore(settings.db_path), settings)
    await agent.handle_message(
        MessageEvent("group", 3023996221, 1078607099, [], "你好", 1, sender_nickname="foodd")
    )
    system = provider.messages[0].content
    assert "夜包子" in system
    assert "foodd" in system
    assert "1078607099" in system
    assert "当前时间" in system


@pytest.mark.asyncio
async def test_sanitize_reply_strips_speaker_and_cq_noise(tmp_path):
    from lumina.agent.loop import _sanitize_reply

    assert (
        _sanitize_reply("[司马当活马懿] [CQ:reply,id=-952015833][CQ:at,qq=3094334362] 才不是呢")
        == "才不是呢"
    )
    assert _sanitize_reply("[10:30] 记得吃午饭") == "[10:30] 记得吃午饭"

    reg = ToolRegistry([])
    provider = FakeProvider([
        ChatResponse(ChatMessage("assistant", "[司马当活马懿] [CQ:at,qq=123] 你好呀"), "stop")
    ])
    client = FakeClient({"get_group_info": {"group_name": "夜包子"}})
    settings = make_settings(tmp_path)
    memory = MemoryStore(settings.db_path)
    agent = Agent(provider, reg, client, memory, settings)
    reply = await agent.handle_message(
        MessageEvent("group", 3023996221, 1078607099, [], "你好", 1, sender_nickname="foodd")
    )
    assert reply == "你好呀"
    recent = await memory.recent("group:1078607099")
    assert recent[-1].content == "你好呀"


def test_should_ignore_group_message_mention_only(tmp_path):
    from lumina.agent.group_config import GroupConfig
    from lumina.main import should_ignore_group_message

    cfg = GroupConfig(str(tmp_path / "group_config.json"))
    cfg.set_reply_mode(715440651, "mention_only")
    plain = MessageEvent("group", 111, 715440651, [], "hello", 1)
    at_bot = MessageEvent(
        "group", 111, 715440651, [{"type": "at", "data": {"qq": "3837425549"}}], "[CQ:at,qq=3837425549] hi", 1
    )
    # 即使启动时 bot_id=0，只要不知道 bot_id 或未 @ 机器人就必须跳过
    assert should_ignore_group_message(cfg, plain, bot_id=0, self_id=0) is True
    assert should_ignore_group_message(cfg, plain, bot_id=0, self_id=3837425549) is True
    assert should_ignore_group_message(cfg, at_bot, bot_id=0, self_id=3837425549) is False

    cfg.set_reply_mode(715440651, "all")
    assert should_ignore_group_message(cfg, plain, bot_id=0, self_id=0) is False


@pytest.mark.asyncio
async def test_quoted_reply_resolves_get_msg_into_context(tmp_path):
    reg = ToolRegistry([])
    provider = FakeProvider([ChatResponse(ChatMessage("assistant", "ok"), "stop")])
    client = FakeClient({
        "get_group_info": {"group_name": "夜包子"},
        "get_msg": {
            "raw_message": "重庆邮电大学明天天气怎么样",
            "sender": {"nickname": "蓝吃白饭"},
        },
    })
    settings = make_settings(tmp_path)
    agent = Agent(provider, reg, client, MemoryStore(settings.db_path), settings)
    await agent.handle_message(
        MessageEvent(
            "group",
            2337302325,
            1078607099,
            [{"type": "reply", "data": {"id": "-1371353607"}}, {"type": "text", "data": {"text": "重新查询"}}],
            "[CQ:reply,id=-1371353607] 重新查询",
            1,
            sender_nickname="4869",
        )
    )
    system = provider.messages[0].content
    assert "重庆邮电大学明天天气怎么样" in system
    assert "message_id=-1371353607" in system
    assert any(c[0] == "get_msg" and c[1] == {"message_id": -1371353607} for c in client.calls)

    from lumina.agent.loop import ALWAYS_ON
    assert "get_group_msg_history" in ALWAYS_ON
    assert "set_essence_msg" in ALWAYS_ON


@pytest.mark.asyncio
async def test_essence_request_prefetches_group_history_message_ids(tmp_path):
    reg = ToolRegistry([])
    provider = FakeProvider([ChatResponse(ChatMessage("assistant", "ok"), "stop")])
    client = FakeClient({
        "get_group_info": {"group_name": "Temu-淘金出海"},
        "get_group_msg_history": {
            "messages": [
                {"message_id": 1786958782, "user_id": 2337302325, "raw_message": "https://example.com/1", "sender": {"nickname": "4869"}},
                {"message_id": 1157540381, "user_id": 2337302325, "raw_message": "https://example.com/2", "sender": {"nickname": "4869"}},
            ]
        },
    })
    settings = make_settings(tmp_path)
    agent = Agent(provider, reg, client, MemoryStore(settings.db_path), settings)
    await agent.handle_message(
        MessageEvent(
            "group",
            2337302325,
            1139553374,
            [{"type": "text", "data": {"text": "将我以上的内容设置为精华"}}],
            "将我以上的内容设置为精华",
            999,
            sender_nickname="4869",
        )
    )
    system = provider.messages[0].content
    assert "message_id=1786958782" in system
    assert "message_id=1157540381" in system
    assert any(c[0] == "get_group_msg_history" for c in client.calls)
