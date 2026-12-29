import pytest

from lumina.agent.knowledge import KnowledgeBase, kb_add_tool, kb_query_tool


@pytest.mark.asyncio
async def test_add_query_list_delete(tmp_path):
    kb = KnowledgeBase(str(tmp_path / "kb.db"))
    await kb.add("user:1", "我喜欢吃火锅")
    await kb.add("user:1", "我的生日是 5 月 1 号")
    await kb.add("user:2", "别人的信息")

    docs = await kb.list_docs("user:1")
    assert len(docs) == 2

    hits = await kb.query("user:1", "生日")
    assert len(hits) == 1
    assert "生日" in hits[0]["text"]

    await kb.delete("user:1", docs[0]["id"])
    assert len(await kb.list_docs("user:1")) == 1


@pytest.mark.asyncio
async def test_kb_tools_scope_by_user(tmp_path):
    kb = KnowledgeBase(str(tmp_path / "kb.db"))
    add = kb_add_tool(kb)
    query = kb_query_tool(kb)
    await add.run({"text": "我养了一只猫"}, None, {"user_id": 111})
    r = await query.run({"query": "猫"}, None, {"user_id": 222})
    assert r["results"] == []
    r = await query.run({"query": "猫"}, None, {"user_id": 111})
    assert len(r["results"]) == 1


@pytest.mark.asyncio
async def test_fts5_multi_keyword_chinese_and_group_shared_kb(tmp_path):
    kb = KnowledgeBase(str(tmp_path / "kb.db"))
    add = kb_add_tool(kb)
    query = kb_query_tool(kb)

    # 群管理员写入群共享知识库 group:1139553374
    res_add = await add.run(
        {"text": "高尔夫打孔毛巾采集规范：主图禁止出现品牌Logo，规格尺寸必须标注厘米单位", "scope": "group"},
        None,
        {"user_id": 2337302325, "group_id": 1139553374, "level": "developer"},
    )
    assert res_add["added"] is True

    # 同一群的普通学员用非连续多关键词查询，能命中群共享知识库！
    hits_same_group = await query.run(
        {"query": "高尔夫毛巾 品牌 厘米"},
        None,
        {"user_id": 888888, "group_id": 1139553374, "level": "user"},
    )
    assert len(hits_same_group["results"]) >= 1
    assert "高尔夫打孔毛巾" in hits_same_group["results"][0]["text"]

    # 其他群（715440651）完全隔离，搜不到 1139553374 的群知识库
    hits_other_group = await query.run(
        {"query": "高尔夫毛巾 品牌"},
        None,
        {"user_id": 888888, "group_id": 715440651, "level": "user"},
    )
    assert hits_other_group["results"] == []

    # delete_any 公共删除接口（供 Web 管理台安全调用，无需触碰私有 _conn）
    deleted = await kb.delete_any(res_add["id"])
    assert deleted is True
    assert await kb.all_docs() == []
    await kb.close()
