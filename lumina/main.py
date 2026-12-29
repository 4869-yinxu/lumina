from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import uvicorn

from lumina.agent.loop import Agent, run_batch_tool
from lumina.agent.knowledge import (
    KnowledgeBase,
    kb_add_tool,
    kb_delete_tool,
    kb_list_tool,
    kb_query_tool,
)
from lumina.agent.group_config import GroupConfig, set_group_config_tool
from lumina.agent.persona import (
    PersonaStore,
    WHALE_PERSONA,
    create_persona_tool,
    list_personas_tool,
    set_persona_tool,
)
from lumina.agent.permissions import (
    PermissionStore,
    grant_permission_tool,
    list_permissions_tool,
    revoke_permission_tool,
    set_risky_permission_tool,
)
from lumina.agent.plugins import PluginManager
from lumina.agent.skills import (
    SkillStore,
    create_skill_tool,
    delete_skill_tool,
    list_skills_tool,
    read_skill_tool,
)
from lumina.agent.task import (
    TaskStore,
    _set_task_context,
    create_task_tool,
    list_tasks_tool,
    submit_task_result_tool,
)
from lumina.agent.memes import (
    MemeStore,
    add_meme_tool,
    delete_meme_tool,
    list_memes_tool,
)
from lumina.agent.profile import UserProfileStore
from lumina.agent.stats import StatsStore
from lumina.agent.voice_tts import VoiceTtsManager
from lumina.agent.wechat_bridge import WeChatBridgeManager
from lumina.agent.tool_retriever import ToolRetriever
from lumina.agent.reminders import (
    ReminderScheduler,
    _set_agent,
    _set_permission_store,
    cancel_reminder_tool,
    list_reminders_tool,
    schedule_cron_tool,
    schedule_reminder_tool,
    update_reminder_tool,
)
from lumina.agent.file_inspector import inspect_file_tool
from lumina.agent.weather import get_weather_tool
from lumina.agent.websearch import web_search_tool
from lumina.config import get_settings
from lumina.llm.embedding import EmbeddingClient
from lumina.llm.provider_manager import ProviderManager, get_embedding_config, load_providers_config
from lumina.memory.store import MemoryStore
from lumina.mcp_client import McpClient, load_mcp_config, mcp_tool_to_agent_tool
from lumina.onebot.client import OneBotClient
from lumina.onebot.events import format_outbound_group_message, is_mentioned, parse_event
from lumina.onebot.schema import load_actions
from lumina.tools.discovery import search_tools_tool
from lumina.tools.registry import ToolRegistry
from lumina.web import app, install_log_ring, state

logger = logging.getLogger("lumina")

ACTIONS_PATH = Path(__file__).parent / "tools" / "snowluma_actions.json"


def should_ignore_group_message(
    group_config: GroupConfig,
    event,
    bot_id: int,
    self_id: int = 0,
) -> bool:
    """mention_only 模式下未 @ 机器人（或 bot_id 未知）时跳过回复，避免启动竞态导致刷屏。"""
    if group_config.reply_mode(event.group_id) != "mention_only":
        return False
    effective_id = bot_id or self_id
    if not effective_id:
        return True
    return not is_mentioned(event, effective_id)


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    install_log_ring()

    settings = get_settings()
    data_dir = Path(settings.db_path).parent
    data_dir.mkdir(parents=True, exist_ok=True)

    # 覆盖管理台持久化的运行时配置
    runtime_cfg_path = data_dir / "runtime_config.json"
    if runtime_cfg_path.exists():
        try:
            overrides = json.loads(runtime_cfg_path.read_text(encoding="utf-8"))
            if isinstance(overrides, dict):
                for k, v in overrides.items():
                    if hasattr(settings, k) and v is not None:
                        setattr(settings, k, v)
        except Exception:  # noqa: BLE001
            pass

    # allowlist = env + 管理台保存的 JSON
    allowlist_path = data_dir / "allowlist.json"
    try:
        saved_allow = json.loads(allowlist_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        saved_allow = []
    allow_risky = set(settings.allow_risky) | set(saved_allow)

    actions = load_actions(ACTIONS_PATH)
    registry = ToolRegistry(actions, allow_risky=allow_risky)
    provider = ProviderManager.from_config(
        load_providers_config(settings.providers_config),
        env_defaults={
            "api_key": settings.deepseek_api_key,
            "base_url": settings.deepseek_base_url,
            "model": settings.deepseek_model,
        },
    )
    state.provider = provider
    client = OneBotClient(
        http_url=settings.snowluma_http_url,
        ws_url=settings.snowluma_ws_url,
        http_token=settings.snowluma_http_token,
        ws_token=settings.snowluma_ws_token,
        reverse_host=settings.reverse_host,
        reverse_port=settings.reverse_port,
    )

    # built-in tools
    scheduler = ReminderScheduler(client, str(data_dir / "scheduler.db"), settings.timezone)
    registry.add(schedule_reminder_tool(scheduler))
    registry.add(schedule_cron_tool(scheduler))
    registry.add(list_reminders_tool(scheduler))
    registry.add(update_reminder_tool(scheduler))
    registry.add(cancel_reminder_tool(scheduler))

    group_config = GroupConfig(str(data_dir / "group_config.json"))
    registry.add(set_group_config_tool(group_config))

    persona_store = PersonaStore(str(data_dir / "personas.json"))
    if not persona_store.data.get("bindings", {}).get("global"):
        pid = persona_store._resolve_id("大肥鱼")
        if not pid:
            pid = persona_store.create("大肥鱼", WHALE_PERSONA)["id"]
        else:
            persona_store.update(pid, "大肥鱼", WHALE_PERSONA)
        persona_store.bind(pid, "global", None)
        logger.info("seeded default persona 大肥鱼")
    registry.add(list_personas_tool(persona_store))
    registry.add(create_persona_tool(persona_store))
    registry.add(set_persona_tool(persona_store))

    permission_store = PermissionStore(str(data_dir / "permissions.json"))
    if not permission_store.data.get("developer"):
        for dev_id in settings.default_developers:
            permission_store.grant(dev_id, "developer", actor="startup-config")
    registry.set_permission_store(permission_store)
    _set_permission_store(permission_store)
    registry.add(list_permissions_tool(permission_store))
    registry.add(grant_permission_tool(permission_store))
    registry.add(revoke_permission_tool(permission_store))
    registry.add(set_risky_permission_tool(registry, allowlist_path, permission_store))

    builtin_skills_dir = Path(__file__).parent.parent / "skills"
    skill_store = SkillStore(
        str(data_dir / "skills.json"),
        skill_dirs=[str(builtin_skills_dir), str(data_dir / "skills")],
    )
    if not any(s.get("name") == "发说说" for s in skill_store.list_skills()):
        skill_store.create(
            "发说说",
            "发条说说,发个朋友圈,发空间,发说说,写说说",
            "用大肥鱼的口吻，调用 send_qzone_msg 发一条俏皮、简短（一两句）、带梗的 QQ 空间说说。"
            "主题从用户消息里提取；用户没给主题就自己挑一个应景的话题。",
        )
        logger.info("seeded skill 发说说")
    registry.add(list_skills_tool(skill_store))
    registry.add(create_skill_tool(skill_store))
    registry.add(delete_skill_tool(skill_store))
    registry.add(read_skill_tool(skill_store))

    task_store = TaskStore(str(data_dir / "tasks.db"))
    _set_task_context(client, task_store, timezone=settings.timezone)
    registry.add(create_task_tool(task_store, scheduler))
    registry.add(list_tasks_tool(task_store))
    registry.add(submit_task_result_tool(task_store))

    meme_store = MemeStore(str(data_dir / "memes.json"))
    registry.add(list_memes_tool(meme_store))
    registry.add(add_meme_tool(meme_store))
    registry.add(delete_meme_tool(meme_store))

    profile_store = UserProfileStore(str(data_dir / "profiles.json"))
    stats_store = StatsStore(str(data_dir / "stats.json"))

    kb = KnowledgeBase(str(data_dir / "knowledge.db"))
    registry.add(kb_add_tool(kb))
    registry.add(kb_query_tool(kb))
    registry.add(kb_list_tool(kb))
    registry.add(kb_delete_tool(kb))

    registry.add(web_search_tool(settings.tavily_api_key))
    registry.add(get_weather_tool())
    registry.add(inspect_file_tool(client))
    registry.add(search_tools_tool(registry))

    # MCP servers：支持 stdio / sse / streamable_http 多协议与群工作区隔离
    mcp_clients = []
    for scfg in load_mcp_config(settings.mcp_config):
        mcp = McpClient.from_config(scfg)
        try:
            await mcp.start()
            try:
                tools = await mcp.list_tools()
            except Exception:
                await mcp.close()
                raise
            for t in tools:
                registry.add(
                    mcp_tool_to_agent_tool(mcp, t, risk=scfg.get("risk", "safe"))
                )
            mcp_clients.append(mcp)
            logger.info("MCP %s (%s): loaded %d tools", mcp.name, mcp.transport, len(tools))
        except Exception as e:  # noqa: BLE001
            logger.warning("MCP %s start failed: %s", scfg.get("name"), e)

    voice_tts = VoiceTtsManager(data_dir)
    wechat_bridge = WeChatBridgeManager(
        data_dir, settings.wechat_gateway_url, settings.wechat_bridge_token
    )

    # plugins：内置插件（随项目分发的 plugins/）+ 用户插件（data/plugins）
    builtin_plugins_dir = Path(__file__).parent.parent / "plugins"
    plugin_manager = PluginManager([str(builtin_plugins_dir), str(data_dir / "plugins")])
    plugin_manager.load(
        registry,
        context={
            "client": client,
            "provider": provider,
            "get_provider": lambda: state.provider,
            "scheduler": scheduler,
            "meme_store": meme_store,
            "stats": stats_store,
            "data_dir": str(data_dir),
            "voice_tts": voice_tts,
            "wechat_bridge": wechat_bridge,
            "permission_store": permission_store,
        },
    )

    # 调度器在插件加载之后再启动：持久化的定时任务反序列化时需要能 import 插件模块。
    scheduler.start()
    plugin_manager.sync_jobs()

    # resolve bot self_id
    bot_id = 0
    try:
        login = await client.call_action("get_login_info", {})
        bot_id = int(login.get("user_id") or 0)
        logger.info("bot self_id = %s", bot_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("get_login_info failed: %s", e)

    memory = MemoryStore(settings.db_path)
    emb = get_embedding_config(load_providers_config(settings.providers_config))
    retriever = (
        ToolRetriever(EmbeddingClient(emb[0], emb[1], api_key=emb[2]))
        if emb
        else ToolRetriever(settings.ollama_url, settings.embedding_model)
    )
    registry.add_change_listener(retriever.mark_dirty)
    try:
        await retriever.build_index(registry.all_tools())
        logger.info("tool embedding index built: %d tools", len(registry.all_tools()))
    except Exception as e:  # noqa: BLE001
        logger.warning("tool index build failed: %s", e)
    agent = Agent(
        provider, registry, client, memory, settings,
        persona_store=persona_store, permission_store=permission_store,
        skill_store=skill_store, task_store=task_store, router=retriever,
        meme_store=meme_store, profile_store=profile_store,
        group_config=group_config,
    )
    _set_agent(agent)
    registry.add(run_batch_tool(agent))

    logger.info(
        "lumina started, reverse WS listening on %s:%s",
        settings.reverse_host,
        settings.reverse_port,
    )

    async def on_event(payload: dict) -> None:
        nonlocal bot_id
        if payload.get("post_type") == "message":
            logger.info("EVENT %s", json.dumps(payload, ensure_ascii=False)[:800])
        if not bot_id and payload.get("self_id"):
            bot_id = int(payload.get("self_id") or 0)
            state.bot_id = bot_id
            logger.info("resolved bot self_id from event = %s", bot_id)
        event = parse_event(payload)
        if event is None:
            return
        if event.message_type == "group":
            ws = group_config.get_workspace(event.group_id)
            if not ws.enabled:
                return
            if should_ignore_group_message(
                group_config, event, bot_id, int(payload.get("self_id") or 0)
            ):
                await agent.record_ambient(event)
                return
        stats_store.bump("messages")
        try:
            reply = await agent.handle_message(event)
            if not reply or not reply.strip():
                return
            if event.message_type == "group":
                await client.call_action(
                    "send_group_msg",
                    {
                        "group_id": event.group_id,
                        "message": format_outbound_group_message(reply),
                    },
                )
            else:
                await client.call_action(
                    "send_private_msg",
                    {"user_id": event.user_id, "message": reply},
                )
        except Exception as e:  # noqa: BLE001
            logger.exception("handle message failed: %s", e)
            err_hint = "抱歉，当前模型或外部服务暂时响应异常，请稍后再试。"
            try:
                if event.message_type == "group":
                    await client.call_action(
                        "send_group_msg",
                        {"group_id": event.group_id, "message": err_hint},
                    )
                else:
                    await client.call_action(
                        "send_private_msg",
                        {"user_id": event.user_id, "message": err_hint},
                    )
            except Exception:  # noqa: BLE001
                pass

    state.settings = settings
    state.registry = registry
    state.provider = provider
    state.retriever = retriever
    state.bot_id = bot_id
    state.scheduler = scheduler
    state.kb = kb
    state.agent = agent
    state.memory = memory
    state.allowlist = allow_risky
    state.allowlist_path = allowlist_path
    state.providers_path = Path(settings.providers_config)
    state.persona = persona_store
    state.permission = permission_store
    state.skill = skill_store
    state.plugins = plugin_manager
    state.task = task_store
    state.meme = meme_store
    state.profile = profile_store
    state.group_config = group_config
    state.stats = stats_store
    state.client = client
    state.tts = voice_tts
    state.wechat = wechat_bridge
    state.data_dir = data_dir
    state.mcp_clients = mcp_clients
    state.mcp_config_path = Path(settings.mcp_config)

    web_server = uvicorn.Server(
        uvicorn.Config(app, host="0.0.0.0", port=8081, log_level="warning")
    )
    try:
        await asyncio.gather(
            client.serve_ws(on_event),
            web_server.serve(),
        )
    finally:
        for c in list(state.mcp_clients):
            try:
                await c.close()
            except Exception:  # noqa: BLE001
                pass
        await memory.close()
        await kb.close()
        await client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
