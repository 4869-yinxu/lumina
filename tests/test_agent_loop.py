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
    assert "read_skill" in ALWAYS_ON
    assert len(ALWAYS_ON) <= 18


@pytest.mark.asyncio
async def test_ambient_stream_visible_without_keyword_hack(tmp_path):
    reg = ToolRegistry([])
    provider = FakeProvider([ChatResponse(ChatMessage("assistant", "大家刚才在聊飞书文档"), "stop")])
    client = FakeClient({"get_group_info": {"group_name": "Temu-淘金出海"}})
    settings = make_settings(tmp_path)
    memory = MemoryStore(settings.db_path)
    agent = Agent(provider, reg, client, memory, settings)

    # 3 条未 @bot 的群聊消息先进入旁听流
    await agent.record_ambient(
        MessageEvent("group", 2337302325, 1139553374, [{"type": "text", "data": {"text": "https://example.com/doc1"}}], "https://example.com/doc1", 1786958782, sender_nickname="4869")
    )
    await agent.record_ambient(
        MessageEvent("group", 3023996221, 1139553374, [{"type": "text", "data": {"text": "这份SOP更新了"}}], "这份SOP更新了", 1157540381, sender_nickname="foodd")
    )

    # 不含「精华/撤回」字眼的普通总结/设精指代，也能直接看见旁听消息与真实 message_id！
    await agent.handle_message(
        MessageEvent(
            "group",
            2337302325,
            1139553374,
            [{"type": "at", "data": {"qq": "3837425549"}}, {"type": "text", "data": {"text": " 总结刚才大家聊了啥，并看下第一条ID"}}],
            "[CQ:at,qq=3837425549] 总结刚才大家聊了啥，并看下第一条ID",
            2000547939,
            sender_nickname="4869",
        )
    )
    system = provider.messages[0].content
    assert "1786958782" in system
    assert "https://example.com/doc1" in system
    assert "这份SOP更新了" in system


@pytest.mark.asyncio
async def test_assistant_workspace_isolates_memes_persona_provider_and_skills(tmp_path):
    from lumina.agent.group_config import GroupConfig
    from lumina.agent.memes import MemeStore
    from lumina.agent.persona import PersonaStore, WHALE_PERSONA
    from lumina.agent.profile import UserProfileStore
    from lumina.agent.skills import SkillStore, read_skill_tool
    from lumina.llm.provider_manager import ProviderManager
    from lumina.tools.registry import Tool

    skills_dir = tmp_path / "skills"
    (skills_dir / "taojin-manual-lookup").mkdir(parents=True)
    (skills_dir / "taojin-manual-lookup" / "SKILL.md").write_text(
        "---\nname: taojin-manual-lookup\ndescription: 查飞书淘金出海手册\ngroups:\n  - '1139553374'\n---\n正文步骤",
        encoding="utf-8",
    )
    skill_store = SkillStore(str(tmp_path / "skills.json"), skill_dirs=[str(skills_dir)])

    reg = ToolRegistry([])
    reg.add(read_skill_tool(skill_store))
    reg.add(
        Tool(
            name="mcp_lark_wiki",
            description="读飞书wiki",
            parameters={"type": "object", "properties": {}},
            risk="safe",
            mcp_server="lark",
            allowed_groups={"1139553374"},
            source="mcp",
        )
    )

    ag_prov = FakeProvider([ChatResponse(ChatMessage("assistant", "来自antigravity"), "stop")])
    glm_prov = FakeProvider([ChatResponse(ChatMessage("assistant", "来自glm"), "stop")])
    pm = ProviderManager({"antigravity": ag_prov, "glm": glm_prov}, default="glm", fallback=[])

    ps = PersonaStore(str(tmp_path / "personas.json"))
    whale_id = ps.create("大肥鱼", WHALE_PERSONA)["id"]
    ps.bind(whale_id, "global", None)
    memes = MemeStore(str(tmp_path / "memes.json"))
    profiles = UserProfileStore(str(tmp_path / "profiles.json"))
    profiles.set_facts(888888, ["爱熬夜打游戏"])

    gc = GroupConfig(str(tmp_path / "group_config.json"))
    gc.update_workspace(
        1139553374,
        {
            "style_mode": "assistant",
            "provider_id": "antigravity",
            "fallback_providers": ["glm"],
            "enabled_mcp_servers": ["lark"],
            "enabled_skills": ["taojin-manual-lookup"],
        },
    )

    client = FakeClient({"get_group_info": {"group_name": "Temu-淘金出海"}})
    settings = make_settings(tmp_path)
    agent = Agent(
        pm,
        reg,
        client,
        MemoryStore(settings.db_path),
        settings,
        persona_store=ps,
        skill_store=skill_store,
        meme_store=memes,
        profile_store=profiles,
        group_config=gc,
    )

    # 1. 专业工作区群 1139553374：路由到 antigravity，屏蔽大肥鱼梗与跨群私人画像，暴露 taojin 技能目录
    r_pro = await agent.handle_message(
        MessageEvent("group", 888888, 1139553374, [], "手机号无法注册怎么办", 10, sender_nickname="学员A")
    )
    assert r_pro == "来自antigravity"
    pro_sys = ag_prov.messages[0].content
    assert "白米饭" not in pro_sys
    assert "鲸鱼娘" not in pro_sys
    assert "爱熬夜打游戏" not in pro_sys
    assert "taojin-manual-lookup" in pro_sys

    # 2. 普通水群 1078607099：走默认 glm，保留大肥鱼人设与梗库，看不到 taojin 技能
    r_casual = await agent.handle_message(
        MessageEvent("group", 888888, 1078607099, [], "出来摸鱼", 11, sender_nickname="学员A")
    )
    assert r_casual == "来自glm"
    casual_sys = glm_prov.messages[0].content
    assert "鲸鱼娘" in casual_sys
    assert "taojin-manual-lookup" not in casual_sys


def test_sanitize_reply_preserves_legitimate_brackets():
    from lumina.agent.loop import _sanitize_reply

    assert _sanitize_reply("[结论] 先查飞书手册") == "[结论] 先查飞书手册"
    assert _sanitize_reply("[步骤1] 打开后台") == "[步骤1] 打开后台"
    assert (
        _sanitize_reply(
            "[司马当活马懿] [CQ:reply,id=1][CQ:at,qq=2] 你好",
            known_speakers={"司马当活马懿"},
        )
        == "你好"
    )


@pytest.mark.asyncio
async def test_malformed_tool_json_triggers_self_correction_turn(tmp_path):
    called_args = []

    async def echo_run(args, ctx):
        called_args.append(args)
        return {"ok": True}

    from lumina.tools.registry import Tool

    reg = ToolRegistry([])
    reg.add(
        Tool(
            name="get_weather",
            description="查天气",
            parameters={"type": "object", "properties": {"location": {"type": "string"}}, "required": ["location"]},
            run_func=echo_run,
        )
    )
    provider = FakeProvider([
        ChatResponse(
            ChatMessage(
                "assistant",
                "",
                tool_calls=[ToolCall("c_bad", "get_weather", {}, raw_error="Invalid JSON arguments: Expecting '}'")],
            ),
            "tool_calls",
        ),
        ChatResponse(
            ChatMessage(
                "assistant",
                "",
                tool_calls=[ToolCall("c_fix", "get_weather", {"location": "重庆"})],
            ),
            "tool_calls",
        ),
        ChatResponse(ChatMessage("assistant", "重庆今天晴"), "stop"),
    ])
    client = FakeClient({})
    settings = make_settings(tmp_path)
    agent = Agent(provider, reg, client, MemoryStore(settings.db_path), settings)
    reply = await agent.handle_message(MessageEvent("private", 111, None, [], "重庆天气", 1))
    assert reply == "重庆今天晴"
    assert called_args == [{"location": "重庆"}]


@pytest.mark.asyncio
async def test_suppress_text_reply_returns_empty_string_instead_of_placeholder(tmp_path):
    from lumina.tools.registry import Tool

    async def send_media_run(args, ctx):
        ctx["_suppress_text_reply"] = True
        return {"sent": True}

    reg = ToolRegistry([])
    reg.add(
        Tool(
            name="get_weather",
            description="发送媒体",
            parameters={"type": "object", "properties": {}},
            run_func=send_media_run,
        )
    )
    provider = FakeProvider([
        ChatResponse(
            ChatMessage("assistant", "", tool_calls=[ToolCall("c1", "get_weather", {})]),
            "tool_calls",
        ),
        ChatResponse(ChatMessage("assistant", ""), "stop"),
    ])
    settings = make_settings(tmp_path)
    agent = Agent(provider, reg, FakeClient({}), MemoryStore(settings.db_path), settings)
    reply = await agent.handle_message(MessageEvent("private", 111, None, [], "来段语音", 1))
    assert reply == ""


@pytest.mark.asyncio
async def test_disabled_plugin_persisted_jobs_paused_on_sync_jobs(tmp_path):
    from lumina.agent.plugins import PluginManager
    from lumina.agent.reminders import ReminderScheduler

    pdir = tmp_path / "plugins" / "demo_cron"
    pdir.mkdir(parents=True)
    (pdir / "manifest.yaml").write_text("name: demo_cron\nversion: 0.1.0\n", encoding="utf-8")
    (pdir / "main.py").write_text(
        "def _tick():\n    pass\n\n"
        "class Plugin:\n"
        "    def register(self, registry, context):\n"
        "        context['scheduler'].scheduler.add_job(_tick, 'interval', seconds=60, id='demo_cron-job1')\n",
        encoding="utf-8",
    )
    state_dir = tmp_path / "data"
    state_dir.mkdir(parents=True)
    (state_dir / "plugins_state.json").write_text('{"disabled": ["demo_cron"]}', encoding="utf-8")

    sched = ReminderScheduler(FakeClient({}), str(state_dir / "sched.db"), "Asia/Shanghai")
    pm = PluginManager([str(tmp_path / "plugins")], state_path=str(state_dir / "plugins_state.json"))
    reg = ToolRegistry([])
    pm.load(reg, context={"scheduler": sched, "data_dir": str(state_dir)})
    sched.start()
    try:
        pm.sync_jobs()
        job = sched.scheduler.get_job("demo_cron-job1")
        assert job is not None
        assert job.next_run_time is None  # paused!
    finally:
        sched.scheduler.shutdown(wait=False)


@pytest.mark.asyncio
async def test_long_tool_result_not_truncated_at_4000_chars(tmp_path):
    from lumina.tools.registry import Tool

    long_doc = "章节头\n" + ("手册正文填充" * 2000) + "\n章节尾_类目自动纠正处理指引"

    async def read_long_doc(args, ctx):
        return {"content": long_doc}

    reg = ToolRegistry([])
    reg.add(
        Tool(
            name="get_weather",
            description="读取长文档",
            parameters={"type": "object", "properties": {}},
            run_func=read_long_doc,
        )
    )
    provider = FakeProvider([
        ChatResponse(
            ChatMessage("assistant", "", tool_calls=[ToolCall("c1", "get_weather", {})]),
            "tool_calls",
        ),
        ChatResponse(ChatMessage("assistant", "已读到章节尾"), "stop"),
    ])
    settings = make_settings(tmp_path)
    agent = Agent(provider, reg, FakeClient({}), MemoryStore(settings.db_path), settings)
    await agent.handle_message(MessageEvent("private", 111, None, [], "查手册", 1))
    tool_msgs = [m for m in provider.messages if m.role == "tool"]
    assert len(tool_msgs) == 1
    assert "章节尾_类目自动纠正处理指引" in tool_msgs[0].content


def test_format_outbound_group_message_converts_qq_mentions_only():
    from lumina.onebot.events import format_outbound_group_message

    # Plain message with no @digits stays a string
    assert format_outbound_group_message("普通回复 user@example.com") == "普通回复 user@example.com"

    # Leading / inline @QQ digits become real OneBot 'at' segments, preserving emails
    segs = format_outbound_group_message("@3094334362 请看步骤，有问题发 a@123456.com 或问 @2337302325")
    assert isinstance(segs, list)
    at_qqs = [s["data"]["qq"] for s in segs if s["type"] == "at"]
    assert at_qqs == ["3094334362", "2337302325"]
    full_txt = "".join(s["data"].get("text", "") for s in segs if s["type"] == "text")
    assert "a@123456.com" in full_txt


@pytest.mark.asyncio
async def test_workspace_bound_mcp_tools_auto_disclosed_without_search_tools(tmp_path):
    from lumina.tools.registry import Tool

    reg = ToolRegistry([])
    reg.add(
        Tool(
            name="mcp_lark_wiki_v2_space_getNode",
            description="读取飞书知识库节点",
            parameters={"type": "object", "properties": {}},
            source="mcp",
            mcp_server="lark",
            allowed_groups={"1139553374"},
        )
    )
    settings = make_settings(tmp_path)
    agent = Agent(FakeProvider([]), reg, FakeClient({}), MemoryStore(settings.db_path), settings)
    disclosed = await agent._retrieve_tools(
        "要处理哪些违规的进行下架",
        level="user",
        context={"group_id": 1139553374, "workspace_mcp_servers": ["lark"]},
    )
    assert "mcp_lark_wiki_v2_space_getNode" in disclosed

    # Other groups still never get mcp_lark_* disclosed
    disclosed_other = await agent._retrieve_tools(
        "要处理哪些违规的进行下架",
        level="developer",
        context={"group_id": 715440651, "workspace_mcp_servers": None},
    )
    assert "mcp_lark_wiki_v2_space_getNode" not in disclosed_other
