import io
import sys
import zipfile
from pathlib import Path

import httpx
import pytest

GATEWAY_ROOT = Path("/Users/a4869/project/ai-bot/wechat-gateway")
if str(GATEWAY_ROOT) not in sys.path:
    sys.path.insert(0, str(GATEWAY_ROOT))

from gateway.mineru_client import MinerUClient  # noqa: E402
from gateway.preprocessor import (  # noqa: E402
    chunk_by_topic,
    expand_keyword_hits_with_context,
    normalize_and_clean_messages,
    resolve_chat_candidates,
)
from gateway.server import app as gw_app, rt as gw_rt  # noqa: E402
from lumina.agent.permissions import PermissionStore
from lumina.agent.plugins import PluginManager
from lumina.agent.wechat_bridge import WeChatBridgeManager
from lumina.tools.discovery import search_tools_tool
from lumina.tools.registry import ToolRegistry
from lumina.web import AUTH_TOKENS, app as lumina_app, state as lumina_state


def test_wechat_preprocessor_and_mineru_zip():
    # Fuzzy contact/group resolution
    sessions = [
        {"id": "12345@chatroom", "name": "项目攻坚群"},
        {"id": "wxid_abc", "nickname": "张三", "remark": "老张（运维）"},
    ]
    cands = resolve_chat_candidates("老张", sessions, [])
    assert cands[0]["id"] == "wxid_abc"
    assert cands[0]["display"] == "老张（运维）"

    # XML quote inlining + noise folding + topic chunking
    quote_xml = (
        "<msg><appmsg><type>57</type><title>明早10点上线</title>"
        "<refermsg><displayname>产品小李</displayname><content>什么时候发版？</content></refermsg>"
        "</appmsg></msg>"
    )
    raw_msgs = [
        {"id": "1", "ts": 1700000000, "sender": "小李", "content": "什么时候发版？"},
        {"id": "2", "ts": 1700000010, "sender": "A", "content": "[动画表情]"},
        {"id": "3", "ts": 1700000015, "sender": "B", "content": "A 拍了拍 B"},
        {"id": "4", "ts": 1700000030, "sender": "老张", "content": quote_xml},
        {"id": "5", "ts": 1700002000, "sender": "小王", "content": "服务器 IP 是 10.0.8.12"},
    ]
    cleaned = normalize_and_clean_messages(raw_msgs)
    assert any("折叠表情/轻互动 ×2" in m["content"] for m in cleaned)
    assert any("(回复 @产品小李「什么时候发版？」) 明早10点上线" in m["content"] for m in cleaned)

    chunks = chunk_by_topic(cleaned, gap_minutes=10)
    assert len(chunks) == 2

    hits = expand_keyword_hits_with_context(cleaned, "10.0.8.12", context_size=1)
    assert len(hits) == 1
    assert "10.0.8.12" in hits[0]["match"]["content"]

    # MinerU zip markdown extraction
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("output/full.md", "# 报销制度\n\n截止日：每月25日")
    assert "每月25日" in MinerUClient._extract_markdown_from_zip(buf.getvalue())


def test_real_wechat_cli_formats_and_group_count_suffix():
    # Exact reproduction of user bug: WeChat UI group title has "(37)" member count
    # AND wechat-cli `sessions` uses `"chat"` + `"username"` fields!
    cli_sessions = [
        {
            "chat": "微笑-A1105-出海跨境电商-11.19",
            "username": "491029384@chatroom",
            "is_group": True,
            "unread": 5,
            "last_message": "下午对一下海外仓报价",
            "timestamp": 1764835200,
        }
    ]
    cands = resolve_chat_candidates("微笑-A1105-出海跨境电商-11.19(37)", cli_sessions, [])
    assert len(cands) >= 1
    assert cands[0]["id"] == "491029384@chatroom"
    assert cands[0]["display"] == "微笑-A1105-出海跨境电商-11.19"

    # wechat-cli `history` returns list[str] formatted lines, NOT list[dict]!
    cli_history_lines = [
        "[2026-12-04 10:15] 王总: 今天重点对齐美区海外仓备货",
        "[2026-12-04 10:16] 小刘: [动画表情]",
        "[2026-12-04 10:16] 小陈 拍了拍 王总",
        "[2026-12-04 10:18] 小陈: 收到，下午三点发报价单\n  ↳ 回复 王总: 今天重点对齐美区海外仓备货",
    ]
    cleaned = normalize_and_clean_messages(cli_history_lines)
    assert len(cleaned) == 3
    assert cleaned[0]["sender"] == "王总"
    assert "海外仓备货" in cleaned[0]["content"]
    assert cleaned[1]["is_noise"] is True
    assert "×2" in cleaned[1]["content"]
    assert cleaned[2]["sender"] == "小陈"
    assert "↳ 回复 王总" in cleaned[2]["content"]


@pytest.mark.asyncio
async def test_key_sync_hmac_and_uninitialized_error_not_swallowed(tmp_path, monkeypatch):
    import hashlib
    import hmac as hmac_mod
    import json
    import os
    import struct

    from gateway.drivers import CompositeWeChatBackend, McpStdioDriver, WechatCliDriver
    from gateway.key_sync import sync_wxkey_to_wechat_cli

    # Create a valid synthetic 4096-byte SQLCipher 4 page1
    db_dir = tmp_path / "db_storage"
    (db_dir / "session").mkdir(parents=True)
    enc_key = os.urandom(32)
    salt = os.urandom(16)
    body_cipher_and_iv = os.urandom(4096 - 16 - 64)
    mac_salt = bytes(b ^ 0x3A for b in salt)
    mac_key = hashlib.pbkdf2_hmac("sha512", enc_key, mac_salt, 2, dklen=32)
    hm = hmac_mod.new(mac_key, body_cipher_and_iv, hashlib.sha512)
    hm.update(struct.pack("<I", 1))
    page1 = salt + body_cipher_and_iv + hm.digest()
    (db_dir / "session" / "session.db").write_bytes(page1)

    wxcli_cfg = tmp_path / "wxcli_config.json"
    wxcli_cfg.write_text(
        json.dumps({"db_root": str(tmp_path), "keys": {"s1": {"key_hex": enc_key.hex()}}}),
        encoding="utf-8",
    )
    out_state = tmp_path / "wechat_cli_state"
    res = sync_wxkey_to_wechat_cli(
        db_dir=str(db_dir),
        wxcli_config_path=wxcli_cfg,
        legacy_keys_path=tmp_path / "empty_all_keys.json",
        out_state_dir=out_state,
    )
    assert res["verified_db_keys_count"] == 1
    assert res["session_db_ready"] is True
    saved_keys = json.loads((out_state / "all_keys.json").read_text(encoding="utf-8"))
    assert saved_keys["session/session.db"]["enc_key"] == enc_key.hex()

    # Verify CompositeWeChatBackend surfaces decryption failure instead of silent []
    cli = WechatCliDriver("wechat-cli", state_dir=tmp_path / "uninit_state")

    async def failing_list_sessions(limit=100):
        raise RuntimeError("wechat-cli 失败: 错误: 无法解密 session.db")

    monkeypatch.setattr(cli, "resolved_bin", lambda: "/usr/bin/true")
    monkeypatch.setattr(cli, "list_sessions", failing_list_sessions)
    monkeypatch.setattr(cli, "list_contacts", failing_list_sessions)

    backend = CompositeWeChatBackend(cli, McpStdioDriver(""))
    monkeypatch.setattr(gw_rt, "backend", backend)
    gw_rt.settings.wechat_bridge_token = "tok-secret"

    gw_transport = httpx.ASGITransport(app=gw_app)
    async with httpx.AsyncClient(transport=gw_transport, base_url="http://gw") as gw_client:
        r = await gw_client.get(
            "/sessions/resolve?q=出海跨境电商",
            headers={"Authorization": "Bearer tok-secret"},
        )
        assert r.status_code == 503
        assert "无法解密" in r.json()["error"] or "密钥" in r.json()["error"]


@pytest.mark.asyncio
async def test_gateway_auth_and_owner_only_lumina_plugin(tmp_path, monkeypatch):
    # Configure gateway runtime with mock backend + summarizer
    gw_rt.settings.wechat_bridge_token = "tok-secret"

    async def fake_list_sessions_and_contacts(limit=120, query=""):
        return ([{"id": "999@chatroom", "name": "夜包子群"}], [])

    async def fake_fetch_messages(target, start_time="", end_time="", limit=400):
        return [
            {"id": "m1", "ts": 1700000100, "sender": "群友甲", "content": "今晚8点评审接口文档"},
            {"id": "m2", "ts": 1700000120, "sender": "群友乙", "content": "收到，我准备PPT"},
        ]

    async def fake_summarize_chunks(chunks, focus_query=""):
        return {
            "llm_source": "deepseek",
            "model": "deepseek-flash",
            "structured": {"overview": "约定今晚8点评审"},
            "markdown": "### 概览\n约定今晚8点评审",
        }

    monkeypatch.setattr(gw_rt.backend, "list_sessions_and_contacts", fake_list_sessions_and_contacts)
    monkeypatch.setattr(gw_rt.backend, "fetch_messages", fake_fetch_messages)
    monkeypatch.setattr(gw_rt.summarizer, "summarize_chunks", fake_summarize_chunks)

    gw_transport = httpx.ASGITransport(app=gw_app)
    async with httpx.AsyncClient(transport=gw_transport, base_url="http://gw") as gw_client:
        # Unauthenticated call to gateway rejected
        r = await gw_client.get("/health")
        assert r.status_code == 401

        r = await gw_client.post(
            "/qa/summarize",
            headers={"Authorization": "Bearer tok-secret"},
            json={"target": "夜包子", "time_range": "all"},
        )
        assert r.status_code == 200
        assert "约定今晚8点评审" in r.json()["markdown"]

    # Now test Lumina plugin 4-layer owner-only enforcement
    perm_store = PermissionStore(str(tmp_path / "perms.json"))
    perm_store.grant("2337302325", "developer", actor="init")
    perm_store.grant("888888", "svip", actor="2337302325")
    perm_store.grant("777777", "vip", actor="2337302325")

    reg = ToolRegistry([], permission_store=perm_store)
    reg.add(search_tools_tool(reg))
    bridge = WeChatBridgeManager(tmp_path, "http://gw", "tok-secret")

    # Route bridge._request through in-memory gw_app
    async def mock_bridge_req(method, path, *, params=None, json_body=None, timeout=90.0):
        async with httpx.AsyncClient(transport=gw_transport, base_url="http://gw") as hc:
            resp = await hc.request(
                method,
                path,
                headers=bridge._headers(),
                params=params,
                json=json_body,
            )
            return resp.json()

    monkeypatch.setattr(bridge, "_request", mock_bridge_req)

    pm = PluginManager(["/Users/a4869/project/ai-bot/lumina/plugins"])
    pm.load(reg, context={"wechat_bridge": bridge, "permission_store": perm_store, "data_dir": str(tmp_path)})

    # 1) user, vip, svip CANNOT see or discover any wechat_* tool
    for role, uid in (("user", 111), ("vip", 777777), ("svip", 888888)):
        ctx = {"user_id": uid, "level": role}
        assert reg.get("wechat_summarize_chat", role, ctx) is None
        search_res = await reg.get("search_tools", role, ctx).run({"query": "微信"}, None, ctx)
        assert all(not m["name"].startswith("wechat_") for m in search_res["matches"])

    # 2) Even if run_func is invoked directly with forged context or non-owner QQ, it is blocked!
    sum_tool = reg.get("wechat_summarize_chat", "developer", {"user_id": 2337302325, "level": "developer"})
    assert sum_tool is not None

    forged_svip = await sum_tool.run({"target": "夜包子"}, None, {"user_id": 888888, "level": "svip"})
    assert "权限拒绝" in forged_svip["error"]

    forged_uid = await sum_tool.run(
        {"target": "夜包子"},
        None,
        {"user_id": 888888, "level": "developer", "trigger_text": "查微信"},
    )
    assert "权限拒绝" in forged_uid["error"]

    # 3) Real owner QQ succeeds (both private & group) and writes audit log!
    ok_res = await sum_tool.run(
        {"target": "夜包子", "time_range": "all"},
        None,
        {
            "user_id": 2337302325,
            "group_id": 1078607099,
            "scope": "group:1078607099",
            "level": "developer",
            "trigger_text": "@bot 夜包子群今天聊了啥",
        },
    )
    assert ok_res["ok"] is True
    assert "约定今晚8点评审" in ok_res["markdown"]
    audits = perm_store.list_all()["audit_log"]
    assert audits[0]["action"] == "wechat_summarize_chat"
    assert audits[0]["actor"] == "2337302325"

    # 4) Web API /api/wechat/health & /api/wechat/qa work for authenticated admin
    old_wechat = lumina_state.wechat
    old_settings = lumina_state.settings
    from lumina.config import Settings
    lumina_state.wechat = bridge
    lumina_state.settings = Settings(admin_password="pw", _env_file=None)
    AUTH_TOKENS["t-admin"] = 9999999999.0
    try:
        lum_transport = httpx.ASGITransport(app=lumina_app)
        async with httpx.AsyncClient(transport=lum_transport, base_url="http://lum") as lc:
            r = await lc.get("/api/wechat/health", headers={"Authorization": "Bearer t-admin"})
            assert r.status_code == 200
            assert r.json()["online"] is True
    finally:
        lumina_state.wechat = old_wechat
        lumina_state.settings = old_settings
        AUTH_TOKENS.pop("t-admin", None)
