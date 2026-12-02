from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from lumina.agent.reminders import (
    ReminderScheduler,
    _fire_reminder,
    _set_client,
    schedule_cron_tool,
    schedule_reminder_tool,
)


class FakeClient:
    def __init__(self):
        self.calls = []

    async def call_action(self, action, params):
        self.calls.append((action, params))
        return {}


@pytest.mark.asyncio
async def test_schedule_list_cancel(tmp_path):
    client = FakeClient()
    s = ReminderScheduler(client, str(tmp_path / "sched.db"))
    try:
        r = await s.schedule(
            {"group_id": 1, "user_id": 2, "delay_seconds": 3600, "message": "做作业"}
        )
        assert r["scheduled"] is True
        assert r["id"]
        jobs = s.list_jobs()
        assert len(jobs) == 1
        assert jobs[0]["kind"] == "once"
        assert jobs[0]["content"] == "做作业"
        c = s.cancel(jobs[0]["id"])
        assert c["cancelled"] is True
        assert s.list_jobs() == []
    finally:
        if s.scheduler.running:
            s.scheduler.shutdown(wait=False)


@pytest.mark.asyncio
async def test_schedule_validation_and_run_at(tmp_path):
    client = FakeClient()
    s = ReminderScheduler(client, str(tmp_path / "sched.db"))
    try:
        assert "error" in await s.schedule({"user_id": 2, "delay_seconds": 0, "message": "x"})
        assert "error" in await s.schedule({"user_id": 2, "delay_seconds": 60, "message": ""})
        assert "error" in await s.schedule({"user_id": 2, "run_at": "bad-date", "message": "x"})

        future = (datetime.now(ZoneInfo("Asia/Shanghai")) + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
        r = await s.schedule({"user_id": 2, "run_at": future, "message": "开会"})
        assert r["scheduled"] is True

        # user cannot schedule into a foreign group
        bad_grp = await s.schedule(
            {"group_id": 999, "user_id": 2, "delay_seconds": 60, "message": "hi"},
            context={"user_id": 2, "group_id": 111, "level": "user"},
        )
        assert "error" in bad_grp
    finally:
        if s.scheduler.running:
            s.scheduler.shutdown(wait=False)


@pytest.mark.asyncio
async def test_schedule_cron_invalid(tmp_path):
    client = FakeClient()
    s = ReminderScheduler(client, str(tmp_path / "sched.db"))
    try:
        assert "error" in await s.schedule_cron({"message": "x", "cron": "bad"})
        assert "error" in await s.schedule_cron({"message": "x", "cron": "99 25 * * *"})
    finally:
        if s.scheduler.running:
            s.scheduler.shutdown(wait=False)


@pytest.mark.asyncio
async def test_schedule_cron_pause_resume_trigger_history(tmp_path):
    client = FakeClient()
    s = ReminderScheduler(client, str(tmp_path / "sched.db"))
    s.start()
    try:
        r = await s.schedule({"user_id": 2, "delay_seconds": 3600, "message": "喝水"})
        jid = r["id"]
        assert s.pause_job(jid)["paused"] is True
        assert s.list_jobs()[0]["paused"] is True
        assert s.resume_job(jid)["resumed"] is True
        assert s.list_jobs()[0]["paused"] is False

        res = await s.trigger_job(jid)
        assert res["triggered"] is True
        assert len(client.calls) == 1
        hist = s.list_history()
        assert len(hist) >= 1
        assert hist[0]["status"] == "ok"
        assert hist[0]["content"] == "喝水"
    finally:
        if s.scheduler.running:
            s.scheduler.shutdown(wait=False)


@pytest.mark.asyncio
async def test_fire_reminder_sends_at_message():
    client = FakeClient()
    _set_client(client)
    await _fire_reminder(1, 2, "做作业")
    action, params = client.calls[0]
    assert action == "send_group_msg"
    assert params["group_id"] == 1
    assert params["message"][0]["type"] == "at"
    assert params["message"][0]["data"]["qq"] == "2"


@pytest.mark.asyncio
async def test_fire_reminder_private():
    client = FakeClient()
    _set_client(client)
    await _fire_reminder(None, 2, "做作业")
    action, params = client.calls[0]
    assert action == "send_private_msg"
    assert params["user_id"] == 2


@pytest.mark.asyncio
async def test_tool_shapes(tmp_path):
    client = FakeClient()
    s = ReminderScheduler(client, str(tmp_path / "sched.db"))
    try:
        assert schedule_reminder_tool(s).to_openai()["function"]["name"] == "schedule_reminder"
        assert schedule_cron_tool(s).to_openai()["function"]["name"] == "schedule_cron"
    finally:
        if s.scheduler.running:
            s.scheduler.shutdown(wait=False)
