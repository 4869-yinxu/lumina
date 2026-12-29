from pathlib import Path

from lumina.onebot.schema import load_actions
from lumina.tools.registry import ToolRegistry

ACTIONS = load_actions(
    Path(__file__).parent.parent / "lumina" / "tools" / "snowluma_actions.json"
)


def test_forbidden_not_loaded():
    reg = ToolRegistry(ACTIONS)
    assert reg.get("bot_exit") is None
    assert reg.get("get_credentials") is None


def test_risky_disabled_by_default():
    reg = ToolRegistry(ACTIONS)
    assert reg.get("set_group_ban") is None
    names = [t["function"]["name"] for t in reg.openai_tools()]
    assert "set_group_ban" not in names
    assert "send_group_msg" in names


def test_risky_enabled_when_whitelisted():
    reg = ToolRegistry(ACTIONS, allow_risky={"set_group_ban"})
    assert reg.get("set_group_ban") is not None
    assert "set_group_ban" in [t["function"]["name"] for t in reg.openai_tools()]


def test_openai_tool_shape():
    tool = ToolRegistry(ACTIONS).get("send_group_msg")
    d = tool.to_openai()
    assert d["type"] == "function"
    assert d["function"]["parameters"]["required"] == ["group_id", "message"]


def test_group_scoped_mcp_tool_isolation_and_removal(tmp_path):
    from lumina.agent.permissions import PermissionStore
    from lumina.tools.registry import Tool

    perm = PermissionStore(str(tmp_path / "perm.json"))
    perm.grant(2337302325, "developer")
    reg = ToolRegistry([], permission_store=perm)
    changes = []
    reg.add_change_listener(lambda: changes.append(1))

    lark_tool = Tool(
        name="mcp_lark_wiki_get",
        description="读取飞书知识库",
        parameters={"type": "object", "properties": {}},
        risk="safe",
        mcp_server="lark",
        allowed_groups={"1139553374"},
        source="mcp",
    )
    mineru_tool = Tool(
        name="mcp_mineru_parse",
        description="解析文档",
        parameters={"type": "object", "properties": {}},
        risk="safe",
        mcp_server="mineru",
        source="mcp",
    )
    reg.add(lark_tool)
    reg.add(mineru_tool)

    # 1. 在其他群（715440651）或私聊，哪怕是 developer 本人也不可见、不可调 lark！
    dev_other_ctx = {"user_id": 2337302325, "group_id": 715440651, "level": "developer"}
    assert reg.get("mcp_lark_wiki_get", "developer", dev_other_ctx) is None
    priv_dev_ctx = {"user_id": 2337302325, "group_id": None, "level": "developer"}
    assert reg.get("mcp_lark_wiki_get", "developer", priv_dev_ctx) is None

    # 2. 在授权群（1139553374），普通群成员（level="user"）也能正常看见并使用 safe 级的 lark！
    user_taojin_ctx = {"user_id": 888888, "group_id": 1139553374, "level": "user"}
    assert reg.get("mcp_lark_wiki_get", "user", user_taojin_ctx) is not None

    # 3. 若某群工作区显式限制 workspace_mcp_servers=["lark"]，则 mineru 在该上下文被屏蔽
    only_lark_ctx = {
        "user_id": 888888,
        "group_id": 1139553374,
        "level": "user",
        "workspace_mcp_servers": ["lark"],
    }
    enabled_names = [t.name for t in reg.enabled_tools("user", only_lark_ctx)]
    assert "mcp_lark_wiki_get" in enabled_names
    assert "mcp_mineru_parse" not in enabled_names

    # 4. 热停止/删除 MCP 时彻底移除僵尸工具并触发变更回调
    removed = reg.remove_by_mcp("lark")
    assert removed == 1
    assert reg.get("mcp_lark_wiki_get", "user", user_taojin_ctx) is None
    assert len(changes) >= 3


def test_remove_by_mcp_does_not_delete_sibling_prefix_server():
    from lumina.tools.registry import Tool

    reg = ToolRegistry([], allow_risky=set())
    reg.add(
        Tool(
            name="mcp_lark_get",
            description="lark tool",
            parameters={"type": "object", "properties": {}},
            source="mcp",
            mcp_server="lark",
        )
    )
    reg.add(
        Tool(
            name="mcp_lark_dev_get",
            description="lark_dev tool",
            parameters={"type": "object", "properties": {}},
            source="mcp",
            mcp_server="lark_dev",
        )
    )
    removed = reg.remove_by_mcp("lark")
    assert removed == 1
    assert reg.get("mcp_lark_get", "user", {}) is None
    assert reg.get("mcp_lark_dev_get", "user", {}) is not None
