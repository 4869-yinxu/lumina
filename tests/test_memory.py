import pytest

from lumina.memory.store import MemoryStore


@pytest.mark.asyncio
async def test_append_and_recent(tmp_path):
    m = MemoryStore(str(tmp_path / "mem.db"))
    await m.append("g:1", "user", "你好")
    await m.append("g:1", "assistant", "你好呀")
    recent = await m.recent("g:1")
    assert [x.content for x in recent] == ["你好", "你好呀"]


@pytest.mark.asyncio
async def test_scopes_isolated(tmp_path):
    m = MemoryStore(str(tmp_path / "mem.db"))
    await m.append("g:1", "user", "a")
    await m.append("u:2", "user", "b")
    assert len(await m.recent("g:1")) == 1
    assert len(await m.recent("u:2")) == 1


@pytest.mark.asyncio
async def test_clear(tmp_path):
    m = MemoryStore(str(tmp_path / "mem.db"))
    await m.append("g:1", "user", "a")
    await m.clear("g:1")
    assert await m.recent("g:1") == []


@pytest.mark.asyncio
async def test_legacy_migration_ambient_stream_and_char_budget(tmp_path):
    import sqlite3

    db_file = tmp_path / "legacy_lumina.db"
    # 构造旧版 5 列 messages 表
    raw_conn = sqlite3.connect(db_file)
    raw_conn.execute(
        "CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, ts INTEGER NOT NULL)"
    )
    raw_conn.execute(
        "INSERT INTO messages (scope, role, content, ts) VALUES ('group:1139553374', 'user', '[4869] 旧消息', 1700000000)"
    )
    raw_conn.commit()
    raw_conn.close()

    m = MemoryStore(str(db_file))
    # 旁听流（mention_only 未 @bot 的群消息，带真实 message_id）
    await m.append(
        "group:1139553374",
        "user",
        "https://feishu.cn/docx/abc",
        user_id=2337302325,
        sender_name="4869",
        message_id=1786958782,
        is_ambient=True,
    )
    await m.append(
        "group:1139553374",
        "user",
        "[4869] 将我以上的内容设置为精华",
        user_id=2337302325,
        sender_name="4869",
        message_id=2000547939,
        is_ambient=False,
    )
    await m.append(
        "group:1139553374",
        "assistant",
        "已为你设为精华",
        tool_summary="set_essence_msg(1786958782)->ok",
    )

    # recent_ambient 包含旁听消息与真实 message_id
    amb = await m.recent_ambient("group:1139553374", limit=10)
    assert any(r["message_id"] == 1786958782 and "feishu.cn" in r["content"] for r in amb)

    # recent 对话轮次不包含纯旁听（is_ambient=True）噪音，且保留旧消息与 tool_summary
    turns = await m.recent("group:1139553374", limit=10, max_chars=8000)
    contents = [t.content for t in turns]
    assert any("旧消息" in c for c in contents)
    assert all("feishu.cn/docx/abc" not in c for c in contents)
    assert any("set_essence_msg(1786958782)->ok" in c for c in contents)

    # user_messages 只抽取指定 user_id 本人的发言（防止画像张冠李戴）
    await m.append("group:1139553374", "user", "[路人甲] 我喜欢吃香菜", user_id=999999, sender_name="路人甲")
    own = await m.recent_user_texts("group:1139553374", user_id=2337302325, limit=10)
    assert all("香菜" not in x for x in own)
    assert any("精华" in x or "feishu" in x for x in own)

    # 验证索引已建立
    await m.close()
    chk = sqlite3.connect(db_file)
    idxs = [r[1] for r in chk.execute("PRAGMA index_list('messages')").fetchall()]
    chk.close()
    assert "idx_messages_scope_id" in idxs


@pytest.mark.asyncio
async def test_memory_deduplicates_same_message_id_in_ambient_and_user_texts(tmp_path):
    m = MemoryStore(str(tmp_path / "dedup.db"))
    # Simulate double-write of the same message_id (e.g. ambient=True then ambient=False)
    await m.append(
        "group:1139553374",
        "user",
        "帮我查下手册",
        user_id=1001,
        sender_name="学员A",
        message_id=555001,
        is_ambient=True,
    )
    await m.append(
        "group:1139553374",
        "user",
        "[学员A] 帮我查下手册",
        user_id=1001,
        sender_name="学员A",
        message_id=555001,
        is_ambient=False,
    )
    amb = await m.recent_ambient("group:1139553374", limit=10)
    assert len([r for r in amb if r["message_id"] == 555001]) == 1
    own = await m.recent_user_texts("group:1139553374", user_id=1001, limit=10)
    assert len(own) == 1
    await m.close()
