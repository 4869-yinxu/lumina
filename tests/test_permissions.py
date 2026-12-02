import pytest

from lumina.agent.permissions import (
    PermissionStore,
    grant_permission_tool,
    list_permissions_tool,
    revoke_permission_tool,
    set_risky_permission_tool,
)
from lumina.agent.reminders import (
    ReminderScheduler,
    _fire_task,
    _set_agent,
    _set_client,
    _set_permission_store,
    cancel_reminder_tool,
    list_reminders_tool,
)
from lumina.onebot.schema import ActionSchema
from lumina.tools.registry import ToolRegistry


def test_svip_cannot_escalate_or_revoke(tmp_path):
    store = PermissionStore(str(tmp_path / "perms.json"))
    store.grant("100", "developer", actor="init")
    store.grant("200", "svip", actor="100")

    reg = ToolRegistry([], permission_store=store)
    reg.add(list_permissions_tool(store))
    reg.add(grant_permission_tool(store))
    reg.add(revoke_permission_tool(store))
    reg.add(set_risky_permission_tool(reg, tmp_path / "allow.json", store))

    # svip can list permissions, but cannot access developer-only tools
    assert reg.get("list_permissions", "svip") is not None
    assert reg.get("grant_permission", "svip") is None
    assert reg.get("revoke_permission", "svip") is None
    assert reg.get("set_risky_permission", "svip") is None

    # developer can access them
    assert reg.get("grant_permission", "developer") is not None
    assert reg.get("revoke_permission", "developer") is not None


@pytest.mark.asyncio
async def test_grant_revoke_defense_in_depth(tmp_path):
    store = PermissionStore(str(tmp_path / "perms.json"))
    store.grant("100", "developer", actor="init")

    g_tool = grant_permission_tool(store)
    r_tool = revoke_permission_tool(store)

    # Even if called directly, non-developer is rejected
    res = await g_tool.run({"user_id": 200, "level": "developer"}, None, {"level": "svip", "user_id": 200})
    assert "error" in res
    assert store.get_level("200") == "user"

    # Developer cannot self-revoke
    res = await r_tool.run({"user_id": 100}, None, {"level": "developer", "user_id": 100})
    assert "error" in res
    assert store.get_level("100") == "developer"

    # Audit log recorded
    assert len(store.list_all()["audit_log"]) >= 1


def test_fine_grained_group_and_user_acl(tmp_path):
    store = PermissionStore(str(tmp_path / "perms.json"))
    store.grant("100", "developer", actor="init")
    store.grant("200", "vip", actor="100")

    actions = [
        ActionSchema("safe_tool", "通用", "安全工具", "safe", []),
        ActionSchema("risky_tool", "群管", "危险工具", "risky", []),
        ActionSchema("other_risky", "群管", "其他危险", "risky", []),
    ]
    reg = ToolRegistry(actions, allow_risky=set(), permission_store=store)

    # Group 999 disables safe_tool and allows risky_tool for vip+
    store.set_group_policy("999", disabled_tools=["safe_tool"], allowed_risky=["risky_tool"])

    vip_ctx_999 = {"user_id": 200, "group_id": 999}
    assert reg.get("safe_tool", "vip", vip_ctx_999) is None
    assert reg.get("risky_tool", "vip", vip_ctx_999) is not None
    assert reg.get("other_risky", "vip", vip_ctx_999) is None

    # Developer bypasses group disabled_tools
    assert reg.get("safe_tool", "developer", {"user_id": 100, "group_id": 999}) is not None

    # User 300 (user level) gets explicit single-tool allow without vip
    store.set_user_policy("300", allowed_tools=["other_risky"], denied_tools=["safe_tool"])
    user_ctx = {"user_id": 300, "group_id": 111}
    assert reg.get("other_risky", "user", user_ctx) is not None
    assert reg.get("safe_tool", "user", user_ctx) is None


@pytest.mark.asyncio
async def test_fire_task_uses_real_level_and_ownership(tmp_path):
    store = PermissionStore(str(tmp_path / "perms.json"))
    _set_permission_store(store)

    class FakeClient:
        async def call_action(self, action, params):
            return {}

    captured = {}

    class FakeAgent:
        async def run_task(self, prompt, context):
            captured["context"] = context
            return "ok"

    _set_client(FakeClient())
    _set_agent(FakeAgent())

    await _fire_task(None, 99999, "do something")
    assert captured["context"]["level"] == "user"

    # Ownership check on reminders
    sched = ReminderScheduler(FakeClient(), str(tmp_path / "sched.db"))
    try:
        # User 111 cannot schedule for user 222
        bad = await sched.schedule(
            {"user_id": 222, "delay_seconds": 60, "message": "hi"},
            context={"user_id": 111, "level": "user"},
        )
        assert "error" in bad

        # User 111 schedules for self
        good = await sched.schedule(
            {"user_id": 111, "delay_seconds": 60, "message": "mine"},
            context={"user_id": 111, "level": "user"},
        )
        assert good["scheduled"] is True

        # User 222 cannot see or cancel user 111's reminder
        l_tool = list_reminders_tool(sched)
        c_tool = cancel_reminder_tool(sched)
        assert (await l_tool.run({}, None, {"user_id": 222, "level": "user"}))["reminders"] == []
        res = await c_tool.run({"id": good["id"]}, None, {"user_id": 222, "level": "user"})
        assert "error" in res
    finally:
        if sched.scheduler.running:
            sched.scheduler.shutdown(wait=False)
        _set_permission_store(None)
