from __future__ import annotations

import pytest

from lumina.agent.profile import UserProfileStore, extract_facts
from lumina.llm.base import ChatMessage, ChatResponse, LLMProvider


class CapturingProvider(LLMProvider):
    def __init__(self, reply_text: str):
        self.reply_text = reply_text
        self.last_messages = []

    async def complete(self, messages, tools, max_tokens=2048):
        self.last_messages = messages
        return ChatResponse(ChatMessage("assistant", self.reply_text), "stop")


@pytest.mark.asyncio
async def test_extract_facts_scopes_target_user_and_caps_max_facts(tmp_path):
    lines = "\n".join(f"- 事实条目 {i}" for i in range(25))
    prov = CapturingProvider(lines)
    store = UserProfileStore(str(tmp_path / "profiles.json"))

    facts = await extract_facts(
        prov,
        ["已有事实"],
        "我平时做跨境电商\n喜欢喝冰美式",
        target_name="4869",
        max_facts=15,
    )
    assert len(facts) == 15
    prompt_sent = prov.last_messages[-1].content
    assert "4869" in prompt_sent

    store.set_facts(2337302325, facts)
    assert len(store.get_facts(2337302325)) == 15
