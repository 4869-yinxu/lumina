from __future__ import annotations

import json
import pytest

from lumina.agent.group_config import GroupConfig, WorkspaceProfile
from lumina.agent.persona import PersonaStore
from lumina.agent.skills import SkillStore, read_skill_tool
from lumina.agent.tool_retriever import ToolRetriever
from lumina.llm.embedding import EmbeddingClient
from lumina.tools.registry import Tool, ToolRegistry


def test_legacy_group_config_and_assistant_workspace_defaults(tmp_path):
    cfg_path = tmp_path / "group_config.json"
    cfg_path.write_text(
        json.dumps({"715440651": {"reply_mode": "mention_only"}}), encoding="utf-8"
    )
    gc = GroupConfig(str(cfg_path))
    w_legacy = gc.get_workspace(715440651)
    assert isinstance(w_legacy, WorkspaceProfile)
    assert w_legacy.reply_mode == "mention_only"
    assert w_legacy.style_mode == "casual"
    assert w_legacy.inject_memes is True
    assert w_legacy.inject_cross_group_profile is True
    assert w_legacy.provider_id is None

    w_unknown = gc.get_workspace(999999)
    assert w_unknown.reply_mode == "mention_only"
    assert w_unknown.style_mode == "casual"
    assert w_unknown.inject_memes is True

    gc.update_workspace(
        1139553374,
        {
            "reply_mode": "mention_only",
            "style_mode": "assistant",
            "provider_id": "antigravity",
            "fallback_providers": ["glm"],
            "enabled_mcp_servers": ["lark", "mineru"],
            "enabled_skills": ["taojin-manual-lookup"],
        },
    )
    w_pro = gc.get_workspace("1139553374")
    assert w_pro.style_mode == "assistant"
    assert w_pro.inject_memes is False
    assert w_pro.inject_cross_group_profile is False
    assert w_pro.provider_id == "antigravity"
    assert w_pro.fallback_providers == ["glm"]
    assert w_pro.enabled_mcp_servers == ["lark", "mineru"]
    assert w_pro.enabled_skills == ["taojin-manual-lookup"]


def test_persona_prefer_group_overrides_personal_casual_persona(tmp_path):
    ps = PersonaStore(str(tmp_path / "personas.json"))
    p_whale = ps.create("大肥鱼", "我是摸鱼鲸鱼娘")["id"]
    p_user = ps.create("猫娘", "喵喵叫")["id"]
    p_pro = ps.create("淘金助教", "专业跨境电商讲师")["id"]
    ps.bind(p_whale, "global", None)
    ps.bind(p_user, "user", 12345)
    ps.bind(p_pro, "group", 1139553374)

    # 默认闲聊群：个人 > 群 > 全局
    assert ps.resolve(1139553374, 12345, prefer_group=False) == "喵喵叫"
    # 专业工作区：群人设优先于个人闲聊人设
    assert ps.resolve(1139553374, 12345, prefer_group=True) == "专业跨境电商讲师"


@pytest.mark.asyncio
async def test_skill_md_progressive_disclosure_scoping_and_traversal_guard(tmp_path):
    skills_root = tmp_path / "skills"
    taojin_dir = skills_root / "taojin-manual-lookup"
    (taojin_dir / "references").mkdir(parents=True)
    (taojin_dir / "SKILL.md").write_text(
        "---\n"
        "name: taojin-manual-lookup\n"
        "display_name: 淘金出海学员手册\n"
        "description: 回答淘金出海学员在 Temu 与跨境电商中的问题\n"
        "groups:\n"
        "  - '1139553374'\n"
        "---\n\n"
        "# 淘金出海手册正文\n请调用 lark-mcp 读取飞书最新目录，详见 @references/feishu-read.md。\n",
        encoding="utf-8",
    )
    (taojin_dir / "references" / "feishu-read.md").write_text(
        "# 飞书读取细则\ntoken: Qwv6wg5cNiGD9akAzaBcFXF3nEM\n", encoding="utf-8"
    )
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("TOP_SECRET", encoding="utf-8")

    store = SkillStore(str(tmp_path / "skills.json"), skill_dirs=[str(skills_root)])
    store.create("发说说", "发说说", "用 post_qzone 发动态")

    # 闲聊群 715440651 看不到限定给 1139553374 的 SKILL.md
    cat_other = store.catalog_for_group(715440651)
    assert all(s["name"] != "taojin-manual-lookup" for s in cat_other)

    # 业务群 1139553374 能看到 Level-1 元数据目录
    cat_taojin = store.catalog_for_group(1139553374, enabled_skills=["taojin-manual-lookup"])
    assert [s["name"] for s in cat_taojin] == ["taojin-manual-lookup"]
    assert "Temu" in cat_taojin[0]["description"]

    # Level-2 & Level-3 按需通过 read_skill 工具读取，且受群作用域和路径穿越保护
    rt = read_skill_tool(store)

    denied = await rt.run({"name": "taojin-manual-lookup"}, None, {"group_id": 715440651})
    assert "error" in denied

    lvl2 = await rt.run({"name": "taojin-manual-lookup"}, None, {"group_id": 1139553374})
    assert "淘金出海手册正文" in lvl2["content"]
    assert "references/feishu-read.md" in lvl2["references"]

    lvl3 = await rt.run(
        {"name": "taojin-manual-lookup", "reference": "references/feishu-read.md"},
        None,
        {"group_id": 1139553374},
    )
    assert "Qwv6wg5cNiGD9akAzaBcFXF3nEM" in lvl3["content"]

    trav = await rt.run(
        {"name": "taojin-manual-lookup", "reference": "../../secret.txt"},
        None,
        {"group_id": 1139553374},
    )
    assert "error" in trav
    assert "TOP_SECRET" not in json.dumps(trav)

    # Global casual JSON skill ("发说说") must NOT trigger in assistant workspace or when excluded from enabled_skills
    store.create("发说说", "发说说,发空间", "用大肥鱼的口吻发一条说说")
    assert store.match("帮我发空间", group_id=1078607099, style_mode="casual") != []
    assert (
        store.match(
            "帮我发空间",
            group_id=1139553374,
            enabled_skills=["taojin-manual-lookup"],
            style_mode="assistant",
        )
        == []
    )
    denied_json = await rt.run(
        {"name": "发说说"},
        None,
        {"group_id": 1139553374, "workspace_skills": ["taojin-manual-lookup"]},
    )
    assert "error" in denied_json

    # Pinned workspace skills (1..3 explicit enabled_skills) preload SKILL.md + compact references
    pinned = store.pinned_prompts_for_group(1139553374, enabled_skills=["taojin-manual-lookup"])
    assert len(pinned) == 1
    assert "淘金出海手册正文" in pinned[0]
    assert "Qwv6wg5cNiGD9akAzaBcFXF3nEM" in pinned[0]
    assert store.pinned_prompts_for_group(715440651, enabled_skills=None) == []


@pytest.mark.asyncio
async def test_tool_retriever_select_from_pre_filtered_candidates():
    class FakeEmb(EmbeddingClient):
        def __init__(self):
            super().__init__("http://fake", "fake")
            self.embedded_inputs = []

        async def embed(self, texts: list[str]) -> list[list[float]]:
            self.embedded_inputs.extend(texts)
            out = []
            for t in texts:
                if "飞书" in t or "wiki" in t:
                    out.append([1.0, 0.0])
                else:
                    out.append([0.0, 1.0])
            return out

    emb = FakeEmb()
    retriever = ToolRetriever(emb)
    t_lark = Tool("mcp_lark_wiki", "读取飞书 wiki 知识库", {"type": "object", "properties": {}})
    t_music = Tool("music_search", "点歌搜音乐", {"type": "object", "properties": {}})

    picked = await retriever.select_from([t_lark, t_music], "查飞书手册", k=1)
    assert picked == ["mcp_lark_wiki"]

    # 第二次在相同候选集检索时复用向量缓存，只对 query 重新 embed
    before_count = len(emb.embedded_inputs)
    picked2 = await retriever.select_from([t_lark, t_music], "搜歌", k=1)
    assert picked2 == ["music_search"]
    assert len(emb.embedded_inputs) == before_count + 1
