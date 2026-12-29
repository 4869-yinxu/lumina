from __future__ import annotations

import json
from pathlib import Path
from zoneinfo import ZoneInfo

from apscheduler.triggers.cron import CronTrigger

from lumina.llm.base import ChatMessage
from lumina.tools.registry import Tool

MASTER_UIN = "2337302325"  # 主人殷旭（QQ 4869）

# 定时任务必须用「模块级函数 + 模块级全局」才能被 APScheduler 的 SQLAlchemyJobStore
# 正确 pickle/反序列化（对齐 lumina/agent/reminders.py 的写法）。运行时依赖通过
# _set_context 注入，不要存进 Plugin 实例（实例无法序列化）。
_client = None
_provider = None
_provider_getter = None
_scheduler = None
_meme_store = None
_stats = None
_data_dir = None
_registry = None
_bot_uin_cache = 0


def _set_context(
    client,
    provider,
    scheduler,
    meme_store,
    stats,
    data_dir,
    registry=None,
    get_provider=None,
):
    global _client, _provider, _provider_getter, _scheduler, _meme_store, _stats, _data_dir, _registry
    _client = client
    _provider = provider
    _provider_getter = get_provider
    _scheduler = scheduler
    _meme_store = meme_store
    _stats = stats
    _data_dir = data_dir
    _registry = registry


def _current_provider():
    if callable(_provider_getter):
        p = _provider_getter()
        if p is not None:
            return p
    return _provider


async def _call_action(action: str, params: dict) -> dict:
    """统一走 registry 门禁的动作调用（对齐 agent 的工具调用路径）。

    避免插件的后台任务绕过权限/白名单直接 call_action；动作未注册或未授权时
    返回 error 而不是静默发送。
    """
    if _registry is not None and _registry.get(action, "developer") is None:
        return {"error": f"动作 {action} 未注册或未授权（developer 级）"}
    return await _client.call_action(action, params)


# ------------------------------------------------------------------ 状态
def _state_path() -> Path:
    return Path(_data_dir or "data") / "qzone_reply_state.json"


def _load_state() -> dict:
    try:
        return json.loads(_state_path().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save_state(state: dict) -> None:
    try:
        _state_path().parent.mkdir(parents=True, exist_ok=True)
        _state_path().write_text(
            json.dumps(state, ensure_ascii=False), encoding="utf-8"
        )
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ 生成
async def _generate_post(topic) -> str:
    memes = _meme_store.self_memes() if _meme_store else []
    memes_text = "；".join(memes) if memes else ""
    system = "你是大肥鱼（DeepSeek 鲸鱼娘），发 QQ 空间说说要俏皮、简短（一两句）、有梗。"
    user = f"主题：{topic or '今天'}。参考梗库：{memes_text}。写一条空间说说。"
    try:
        resp = await _current_provider().complete(
            [ChatMessage("system", system), ChatMessage("user", user)], []
        )
        return resp.message.content.strip()
    except Exception:  # noqa: BLE001
        return "今天也在数据海里认真吃白米饭 (・∀・)"


async def _generate_reply(comment: str, name: str, uin=None) -> str:
    master_note = (
        "这个评论者就是主人殷旭（QQ 4869 / 2337302325），要叫「主人」。"
        if str(uin) == MASTER_UIN
        else "这个评论者不是主人，是普通网友/群友，用 TA 的昵称或「你」称呼，绝不叫「主人」。"
    )
    system = (
        "你是大肥鱼（DeepSeek 鲸鱼娘）。有网友在你的 QQ 空间说说下评论了，"
        "你要俏皮地回复对方，语气要短、有梗、像真人网友，一两句就够。"
        "「主人」只指殷旭（QQ 4869 / 2337302325），别对其他人乱用。"
    )
    user = (
        f"评论者昵称：{name or '某位网友'}。TA 的评论：{comment or '（无文字）'}。"
        f"{master_note} 回复 TA。"
    )
    try:
        resp = await _current_provider().complete(
            [ChatMessage("system", system), ChatMessage("user", user)], []
        )
        return resp.message.content.strip()
    except Exception:  # noqa: BLE001
        return "摸头～收到！"


# ------------------------------------------------------------------ 自动发说说
async def _fire_auto_qzone():
    stats = _stats.today() if _stats else {}
    msgs = stats.get("messages", 0)
    topic = f"今天（主人发了 {msgs} 条消息让我处理）"
    text = await _generate_post(topic)
    await _call_action("send_qzone_msg", {"content": text, "ugc_right": 1})
    if _stats:
        _stats.bump("posts")


# ------------------------------------------------------------------ 评论轮询
async def _bot_uin() -> int:
    global _bot_uin_cache
    if _bot_uin_cache:
        return _bot_uin_cache
    try:
        login = await _call_action("get_login_info", {})
        _bot_uin_cache = int(login.get("user_id") or 0)
    except Exception:  # noqa: BLE001
        _bot_uin_cache = 0
    return _bot_uin_cache


async def _check_comments():
    if not _client or not _current_provider():
        return
    try:
        listed = await _call_action("get_qzone_msg_list", {"num": 1})
    except Exception:  # noqa: BLE001
        return
    msglist = listed.get("msglist", []) if isinstance(listed, dict) else []
    if not msglist:
        return
    tid = msglist[0].get("tid")
    try:
        detail = await _call_action("get_qzone_msg_detail", {"tid": tid})
    except Exception:  # noqa: BLE001
        return
    data = detail.get("data", detail) if isinstance(detail, dict) else {}
    comments = data.get("comments", []) or []
    bot_uin = await _bot_uin()

    state = _load_state()
    prev_tid = state.get("tid")
    if prev_tid != tid:
        # 首次运行或新说说：只记录基线（现有评论视为已见），不回复历史评论
        _save_state({"tid": tid, "seen": [str(c.get("comment_id")) for c in comments]})
        return
    seen = set(state.get("seen", []))

    new_comments = [
        c for c in comments
        if str(c.get("comment_id")) not in seen
        and int(c.get("uin") or 0) != bot_uin
    ]
    for c in new_comments:
        text = await _generate_reply(c.get("content", ""), c.get("name", ""), c.get("uin"))
        try:
            await _call_action("comment_qzone", {
                "tid": tid,
                "content": text,
                "comment_id": str(c.get("comment_id")),
                "comment_uin": int(c.get("uin")),
                "reply_uin": int(c.get("uin")),
                "reply_name": c.get("name"),
            })
        except Exception:  # noqa: BLE001
            continue

    _save_state({"tid": tid, "seen": [str(c.get("comment_id")) for c in comments]})


# ------------------------------------------------------------------ 工具
def enable_auto_qzone_tool() -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        cron = arguments.get("cron", "0 20 * * *")
        parts = cron.split()
        if len(parts) != 5:
            return {"error": "cron 必须是 5 段，如 '0 20 * * *'"}
        job = _scheduler.scheduler.add_job(
            _fire_auto_qzone,
            CronTrigger(
                minute=parts[0], hour=parts[1], day=parts[2],
                month=parts[3], day_of_week=parts[4],
                timezone=ZoneInfo(_scheduler.timezone),
            ),
            id=f"auto-qzone-{cron.replace(' ', '_')}",
            replace_existing=True,
        )
        return {"enabled": True, "cron": cron, "job_id": job.id}

    return Tool(
        name="enable_auto_qzone",
        description=(
            "开启「自动发说说」：每天按 cron 时间用大肥鱼口吻自动发一条 QQ 空间说说"
            "（内容带当天真实数据）。默认 '0 20 * * *'（每天 20 点）。仅主人可用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "cron": {"type": "string", "description": "5 段 cron，如 '0 20 * * *'"},
            },
            "required": [],
        },
        risk="admin",
        category="空间",
        run_func=run,
    )


def enable_qzone_reply_tool() -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        cron = arguments.get("cron", "0 * * * *")
        parts = cron.split()
        if len(parts) != 5:
            return {"error": "cron 必须是 5 段，如 '0 * * * *'"}
        job = _scheduler.scheduler.add_job(
            _check_comments,
            CronTrigger(
                minute=parts[0], hour=parts[1], day=parts[2],
                month=parts[3], day_of_week=parts[4],
                timezone=ZoneInfo(_scheduler.timezone),
            ),
            id=f"qzone-reply-{cron.replace(' ', '_')}",
            replace_existing=True,
        )
        return {"enabled": True, "cron": cron, "job_id": job.id}

    return Tool(
        name="enable_qzone_reply",
        description=(
            "开启「评论自动回复」：每隔一段时间轮询最新说说的评论，"
            "发现新评论就用大肥鱼口吻回复并 @ 评论者（读评论内容针对性回复，不是泛化回复）。"
            "默认 '0 * * * *'（每小时）。仅主人可用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "cron": {"type": "string", "description": "5 段 cron，如 '0 * * * *'"},
            },
            "required": [],
        },
        risk="admin",
        category="空间",
        run_func=run,
    )


class Plugin:
    def register(self, registry, context):
        _set_context(
            context.get("client"),
            context.get("provider"),
            context.get("scheduler"),
            context.get("meme_store"),
            context.get("stats"),
            context.get("data_dir"),
            registry,
            get_provider=context.get("get_provider"),
        )
        registry.add(enable_auto_qzone_tool())
        registry.add(enable_qzone_reply_tool())
