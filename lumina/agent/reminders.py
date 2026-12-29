from __future__ import annotations

import json
import logging
import time
import uuid
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

from lumina.tools.registry import Tool

logger = logging.getLogger("lumina")

_client = None
_agent = None
_permission_store = None
_history: deque[dict] = deque(maxlen=100)
_history_path: Path | None = None


def _set_client(client):
    global _client
    _client = client


def _set_agent(agent):
    global _agent
    _agent = agent


def _set_permission_store(store):
    global _permission_store
    _permission_store = store


def _load_history(path: Path) -> None:
    global _history_path
    _history_path = path
    if path.exists():
        try:
            items = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(items, list):
                _history.clear()
                for item in items[-100:]:
                    _history.append(item)
        except Exception:  # noqa: BLE001
            pass


def _record_history(entry: dict) -> None:
    _history.appendleft(entry)
    if _history_path is not None:
        try:
            _history_path.parent.mkdir(parents=True, exist_ok=True)
            _history_path.write_text(
                json.dumps(list(_history), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:  # noqa: BLE001
            pass


async def _fire_reminder(group_id, user_id, message):
    """一次性提醒：直接发送写好的文字。"""
    t0 = time.time()
    try:
        if group_id:
            payload = [
                {"type": "at", "data": {"qq": str(user_id)}},
                {"type": "text", "data": {"text": " " + message}},
            ]
            await _client.call_action(
                "send_group_msg", {"group_id": group_id, "message": payload}
            )
            if _agent is not None and getattr(_agent, "memory", None) is not None:
                await _agent.memory.append(
                    f"group:{group_id}", "assistant", f"@{user_id} {message}"
                )
        else:
            await _client.call_action(
                "send_private_msg", {"user_id": user_id, "message": message}
            )
            if _agent is not None and getattr(_agent, "memory", None) is not None:
                await _agent.memory.append(
                    f"private:{user_id}", "assistant", str(message)
                )
        _record_history(
            {
                "ts": int(time.time()),
                "kind": "once",
                "group_id": group_id,
                "user_id": user_id,
                "content": str(message)[:120],
                "status": "ok",
                "latency_ms": int((time.time() - t0) * 1000),
                "error": "",
            }
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("fire reminder failed: %s", e)
        _record_history(
            {
                "ts": int(time.time()),
                "kind": "once",
                "group_id": group_id,
                "user_id": user_id,
                "content": str(message)[:120],
                "status": "error",
                "latency_ms": int((time.time() - t0) * 1000),
                "error": str(e),
            }
        )


async def _fire_task(group_id, user_id, task_prompt):
    """周期/复杂任务：把 task_prompt 交给 agent 真正执行（查天气、联网、推理），再发结果。"""
    t0 = time.time()
    level = (
        _permission_store.get_level(user_id)
        if (_permission_store is not None and user_id is not None)
        else "user"
    )
    context = {
        "scope": f"task:{group_id or user_id}",
        "user_id": user_id,
        "group_id": group_id,
        "nickname": "",
        "level": level,
    }
    try:
        reply = await _agent.run_task(task_prompt, context)
        if group_id:
            payload = [
                {"type": "at", "data": {"qq": str(user_id)}},
                {"type": "text", "data": {"text": " " + reply}},
            ]
            await _client.call_action(
                "send_group_msg", {"group_id": group_id, "message": payload}
            )
            if _agent is not None and getattr(_agent, "memory", None) is not None:
                await _agent.memory.append(
                    f"group:{group_id}", "assistant", f"@{user_id} {reply}"
                )
        else:
            await _client.call_action(
                "send_private_msg", {"user_id": user_id, "message": reply}
            )
            if _agent is not None and getattr(_agent, "memory", None) is not None:
                await _agent.memory.append(
                    f"private:{user_id}", "assistant", str(reply)
                )
        _record_history(
            {
                "ts": int(time.time()),
                "kind": "cron",
                "group_id": group_id,
                "user_id": user_id,
                "content": str(task_prompt)[:120],
                "reply": str(reply)[:160],
                "status": "ok",
                "latency_ms": int((time.time() - t0) * 1000),
                "error": "",
            }
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("fire cron task failed: %s", e)
        _record_history(
            {
                "ts": int(time.time()),
                "kind": "cron",
                "group_id": group_id,
                "user_id": user_id,
                "content": str(task_prompt)[:120],
                "status": "error",
                "latency_ms": int((time.time() - t0) * 1000),
                "error": str(e),
            }
        )


def _describe_trigger(trigger) -> str:
    if isinstance(trigger, CronTrigger):
        fields = {f.name: str(f) for f in trigger.fields}
        return " ".join(
            fields.get(k, "*") for k in ("minute", "hour", "day", "month", "day_of_week")
        )
    if isinstance(trigger, DateTrigger):
        return trigger.run_date.strftime("%Y-%m-%d %H:%M:%S")
    return str(trigger)


class ReminderScheduler:
    def __init__(self, client, db_path: str, timezone: str = "Asia/Shanghai"):
        _set_client(client)
        _load_history(Path(db_path).parent / "reminder_history.json")
        self.timezone = timezone
        self.scheduler = AsyncIOScheduler(
            timezone=timezone,
            job_defaults={
                "misfire_grace_time": 300,
                "coalesce": True,
                "max_instances": 1,
            },
        )
        self.scheduler.add_jobstore(
            SQLAlchemyJobStore(url=f"sqlite:///{db_path}"), "default"
        )

    def start(self) -> None:
        # 在插件加载之后调用：持久化 job 反序列化时需要能 import 插件模块。
        self.scheduler.start()

    def _validate_scope(self, group_id, user_id, context: dict | None) -> tuple[bool, str, object]:
        ctx = context or {}
        if ctx.get("user_id") and ctx.get("level", "user") in ("user", "vip"):
            if user_id and str(user_id) != str(ctx["user_id"]):
                return False, "权限不足：只能为自己设定任务", user_id
            if group_id and str(group_id) != str(ctx.get("group_id") or ""):
                return False, "权限不足：不能向其他群设定定时任务", user_id
            return True, "", ctx["user_id"]
        return True, "", user_id

    async def schedule(self, arguments: dict, context: dict | None = None) -> dict:
        group_id = arguments.get("group_id")
        user_id = arguments.get("user_id")
        ok, err, user_id = self._validate_scope(group_id, user_id, context)
        if not ok:
            return {"error": err}

        message = (arguments.get("message") or "").strip()
        if not message:
            return {"error": "提醒内容不能为空"}

        tz = ZoneInfo(self.timezone)
        now = datetime.now(tz)
        run_at_str = (arguments.get("run_at") or "").strip()
        if run_at_str:
            try:
                parsed = datetime.fromisoformat(run_at_str.replace("Z", "+00:00"))
                run_at = parsed.astimezone(tz) if parsed.tzinfo else parsed.replace(tzinfo=tz)
            except ValueError:
                return {"error": "run_at 时间格式无效，请使用 YYYY-MM-DD HH:MM:SS"}
            if run_at <= now:
                return {"error": "指定提醒时间必须晚于当前时间"}
        else:
            delay = int(arguments.get("delay_seconds", 0))
            if delay <= 0:
                return {"error": "delay_seconds 必须大于 0"}
            run_at = now + timedelta(seconds=delay)

        job = self.scheduler.add_job(
            _fire_reminder,
            DateTrigger(run_date=run_at),
            args=[group_id, user_id, message],
            id=f"remind-{uuid.uuid4().hex[:12]}",
            replace_existing=True,
        )
        return {
            "scheduled": True,
            "id": job.id,
            "run_at": run_at.strftime("%Y-%m-%d %H:%M:%S"),
        }

    async def schedule_cron(self, arguments: dict, context: dict | None = None) -> dict:
        group_id = arguments.get("group_id")
        user_id = arguments.get("user_id")
        ok, err, user_id = self._validate_scope(group_id, user_id, context)
        if not ok:
            return {"error": err}

        task = (arguments.get("task") or arguments.get("message") or "").strip()
        if not task:
            return {"error": "任务内容不能为空"}
        cron = (arguments.get("cron") or "").strip()
        parts = cron.split()
        if len(parts) != 5:
            return {"error": "cron 必须是 5 段：分 时 日 月 周，例如 '0 23 * * *'"}
        try:
            trigger = CronTrigger(
                minute=parts[0],
                hour=parts[1],
                day=parts[2],
                month=parts[3],
                day_of_week=parts[4],
                timezone=ZoneInfo(self.timezone),
            )
        except Exception as e:  # noqa: BLE001
            return {"error": f"cron 表达式无效: {e}"}

        job = self.scheduler.add_job(
            _fire_task,
            trigger,
            args=[group_id, user_id, task],
            id=f"cron-{uuid.uuid4().hex[:12]}",
            replace_existing=True,
        )
        return {"scheduled": True, "id": job.id, "cron": cron}

    def update_job(
        self,
        job_id: str,
        delay_seconds: int | None = None,
        cron: str | None = None,
        content: str | None = None,
        run_at: str | None = None,
    ) -> dict:
        job = self.scheduler.get_job(job_id)
        if not job:
            return {"error": f"任务 {job_id} 不存在"}
        args = list(job.args)
        if content is not None and len(args) >= 3:
            args[2] = content
        if run_at:
            tz = ZoneInfo(self.timezone)
            try:
                parsed = datetime.fromisoformat(run_at.replace("Z", "+00:00"))
                dt = parsed.astimezone(tz) if parsed.tzinfo else parsed.replace(tzinfo=tz)
            except ValueError:
                return {"error": "run_at 时间格式无效"}
            self.scheduler.reschedule_job(job_id, trigger=DateTrigger(run_date=dt))
        elif delay_seconds is not None:
            if int(delay_seconds) <= 0:
                return {"error": "delay_seconds 必须大于 0"}
            dt = datetime.now(ZoneInfo(self.timezone)) + timedelta(seconds=int(delay_seconds))
            self.scheduler.reschedule_job(job_id, trigger=DateTrigger(run_date=dt))
        elif cron is not None:
            parts = cron.strip().split()
            if len(parts) != 5:
                return {"error": "cron 格式错误"}
            try:
                trigger = CronTrigger(
                    minute=parts[0],
                    hour=parts[1],
                    day=parts[2],
                    month=parts[3],
                    day_of_week=parts[4],
                    timezone=ZoneInfo(self.timezone),
                )
            except Exception as e:  # noqa: BLE001
                return {"error": f"cron 表达式无效: {e}"}
            self.scheduler.reschedule_job(job_id, trigger=trigger)
        self.scheduler.modify_job(job_id, args=args)
        return {"updated": True, "id": job_id}

    def pause_job(self, job_id: str) -> dict:
        job = self.scheduler.get_job(job_id)
        if not job:
            return {"error": f"任务 {job_id} 不存在"}
        self.scheduler.pause_job(job_id)
        return {"paused": True, "id": job_id}

    def resume_job(self, job_id: str) -> dict:
        job = self.scheduler.get_job(job_id)
        if not job:
            return {"error": f"任务 {job_id} 不存在"}
        self.scheduler.resume_job(job_id)
        return {"resumed": True, "id": job_id}

    async def trigger_job(self, job_id: str) -> dict:
        job = self.scheduler.get_job(job_id)
        if not job:
            return {"error": f"任务 {job_id} 不存在"}
        res = job.func(*job.args, **job.kwargs)
        if hasattr(res, "__await__"):
            await res
        return {"triggered": True, "id": job_id}

    def list_jobs(self) -> list[dict]:
        out = []
        for j in self.scheduler.get_jobs():
            nrt = getattr(j, "next_run_time", None)
            args = list(j.args)
            func_name = getattr(j.func, "__name__", "")
            if func_name == "_fire_task_deadline":
                kind = "task"
                gid = None
                uid = args[1] if len(args) > 1 else None
                content = f"协作任务截止汇总 ({args[0]})" if args else "协作任务截止汇总"
            else:
                kind = (
                    "cron"
                    if j.id.startswith("cron-")
                    else ("once" if j.id.startswith("remind-") else "plugin")
                )
                gid = args[0] if len(args) > 0 else None
                uid = args[1] if len(args) > 1 else None
                content = args[2] if len(args) > 2 else ""
            out.append(
                {
                    "id": j.id,
                    "kind": kind,
                    "trigger": _describe_trigger(j.trigger),
                    "next_run": nrt.strftime("%Y-%m-%d %H:%M:%S") if nrt else "",
                    "paused": self.scheduler.running and nrt is None,
                    "group_id": gid,
                    "user_id": uid,
                    "content": content,
                    "args": args,
                }
            )
        return out

    def list_history(self, limit: int = 50) -> list[dict]:
        return list(_history)[:limit]

    def cancel(self, job_id: str) -> dict:
        try:
            self.scheduler.remove_job(job_id)
            return {"cancelled": True, "id": job_id}
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}

    def schedule_once(self, func, args, run_at) -> str:
        """调度一个一次性回调（用于任务截止等）。返回 job id。"""
        job = self.scheduler.add_job(
            func,
            DateTrigger(run_date=run_at),
            args=args,
            id=f"once-{uuid.uuid4().hex[:12]}",
        )
        return job.id


def schedule_reminder_tool(scheduler: ReminderScheduler) -> Tool:
    return Tool(
        name="schedule_reminder",
        description=(
            "设定一个一次性提醒：在 delay_seconds 秒后或指定 run_at 时间提醒 user_id（群聊会艾特）。"
            "「X分钟后/小时后提醒我」「今天20:30提醒我做某事」用本工具。"
            "把「我」解析为发送者 user_id。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "group_id": {"type": "integer", "description": "群号；私聊则省略"},
                "user_id": {"type": "integer", "description": "要提醒的用户 QQ 号"},
                "delay_seconds": {"type": "integer", "description": "延迟多少秒后提醒"},
                "run_at": {"type": "string", "description": "可选：精确时间 YYYY-MM-DD HH:MM:SS"},
                "message": {"type": "string", "description": "提醒内容"},
            },
            "required": ["user_id", "message"],
        },
        risk="safe",
        category="定时任务",
        run_func=scheduler.schedule,
    )


def schedule_cron_tool(scheduler: ReminderScheduler) -> Tool:
    return Tool(
        name="schedule_cron",
        description=(
            "设定一个周期性重复任务：到点后 agent 会真正执行 task 描述的任务（例如联网查天气、推理）再把结果艾特用户。"
            "cron 为「分 时 日 月 周」5 段（每天8点='0 8 * * *'、每天23点='0 23 * * *'、每周一9点='0 9 * * 1'）。"
            "用户说「每天X点/每周X/每晚」等重复任务时调用。task 要写清要查什么、给出什么建议。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "group_id": {"type": "integer", "description": "群号；私聊则省略"},
                "user_id": {"type": "integer", "description": "要提醒的用户 QQ 号"},
                "cron": {"type": "string", "description": "5 段 cron 表达式，如 '0 23 * * *'"},
                "task": {"type": "string", "description": "要执行的任务描述，如「查明天重庆南山天气，给出带伞和穿衣建议」"},
            },
            "required": ["cron", "task"],
        },
        risk="safe",
        category="定时任务",
        run_func=scheduler.schedule_cron,
    )


def _can_access_job(scheduler: ReminderScheduler, job_id: str, context: dict | None) -> bool:
    ctx = context or {}
    if ctx.get("level", "developer") in ("svip", "developer"):
        return True
    uid = ctx.get("user_id")
    if not uid:
        return True
    job = scheduler.scheduler.get_job(job_id)
    if not job:
        return True
    job_uid = job.args[1] if len(job.args) > 1 else None
    return str(job_uid) == str(uid)


def list_reminders_tool(scheduler: ReminderScheduler) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        jobs = scheduler.list_jobs()
        ctx = context or {}
        if ctx.get("user_id") and ctx.get("level", "developer") not in ("svip", "developer"):
            uid = str(ctx["user_id"])
            jobs = [j for j in jobs if len(j.get("args", [])) > 1 and str(j["args"][1]) == uid]
        return {"reminders": jobs}

    return Tool(
        name="list_reminders",
        description="列出当前所有已设定的提醒/周期任务。",
        parameters={"type": "object", "properties": {}, "required": []},
        risk="safe",
        category="定时任务",
        run_func=run,
    )


def update_reminder_tool(scheduler: ReminderScheduler) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        jid = arguments.get("id", "")
        if not _can_access_job(scheduler, jid, context):
            return {"error": "权限不足：只能修改自己设定的任务"}
        return scheduler.update_job(
            jid,
            delay_seconds=arguments.get("delay_seconds"),
            cron=arguments.get("cron"),
            content=arguments.get("message") or arguments.get("task"),
            run_at=arguments.get("run_at"),
        )

    return Tool(
        name="update_reminder",
        description=(
            "修改一个已存在的提醒/周期任务：改时间或改内容。"
            "改一次性提醒时间用 delay_seconds 或 run_at；改周期任务用 cron；改内容用 message/task。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "任务 id（来自 list_reminders）"},
                "delay_seconds": {"type": "integer", "description": "新延迟秒数（一次性提醒）"},
                "run_at": {"type": "string", "description": "新触发时间 YYYY-MM-DD HH:MM:SS"},
                "cron": {"type": "string", "description": "新 cron 表达式（周期任务）"},
                "message": {"type": "string", "description": "新的提醒内容或任务描述"},
            },
            "required": ["id"],
        },
        risk="safe",
        category="定时任务",
        run_func=run,
    )


def cancel_reminder_tool(scheduler: ReminderScheduler) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        jid = arguments.get("id", "")
        if not _can_access_job(scheduler, jid, context):
            return {"error": "权限不足：只能取消自己设定的任务"}
        return scheduler.cancel(jid)

    return Tool(
        name="cancel_reminder",
        description="取消一个提醒/周期任务。",
        parameters={
            "type": "object",
            "properties": {"id": {"type": "string", "description": "任务 id"}},
            "required": ["id"],
        },
        risk="safe",
        category="定时任务",
        run_func=run,
    )
