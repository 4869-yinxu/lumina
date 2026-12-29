import pytest

from lumina.llm.base import ChatMessage, ChatResponse, LLMProvider
from lumina.llm.provider_manager import ProviderManager


class FailingProvider(LLMProvider):
    async def complete(self, messages, tools, max_tokens=2048):
        raise RuntimeError("boom")


class OkProvider(LLMProvider):
    def __init__(self, tag):
        self.tag = tag

    async def complete(self, messages, tools, max_tokens=2048):
        return ChatResponse(ChatMessage("assistant", f"from {self.tag}"), "stop")


@pytest.mark.asyncio
async def test_fallback_on_failure():
    m = ProviderManager({"a": FailingProvider(), "b": OkProvider("b")}, "a", ["b"])
    r = await m.complete([ChatMessage("user", "hi")], [])
    assert r.message.content == "from b"


@pytest.mark.asyncio
async def test_default_used_first():
    m = ProviderManager({"a": OkProvider("a"), "b": OkProvider("b")}, "a", ["b"])
    r = await m.complete([], [])
    assert r.message.content == "from a"


def test_from_config_builds_providers():
    cfg = {
        "providers": [{"id": "p1", "base_url": "http://x", "api_key": "k", "model": "m"}],
        "default_provider": "p1",
        "fallback": [],
    }
    m = ProviderManager.from_config(cfg, env_defaults={"api_key": "dk", "base_url": "d", "model": "dm"})
    assert "p1" in m.providers
    assert m.default == "p1"


def test_from_config_empty_falls_back_to_env():
    m = ProviderManager.from_config(
        None, env_defaults={"api_key": "dk", "base_url": "http://d", "model": "dm"}
    )
    assert "deepseek" in m.providers
    assert m.default == "deepseek"


class CountingFailProvider(LLMProvider):
    def __init__(self, provider_type="chat"):
        self.calls = 0
        self.provider_type = provider_type

    async def complete(self, messages, tools, max_tokens=2048):
        self.calls += 1
        raise RuntimeError("503 Service Unavailable")


class CountingOkProvider(LLMProvider):
    def __init__(self, tag, provider_type="chat"):
        self.tag = tag
        self.calls = 0
        self.provider_type = provider_type

    async def complete(self, messages, tools, max_tokens=2048):
        self.calls += 1
        return ChatResponse(ChatMessage("assistant", f"from {self.tag}"), "stop")


@pytest.mark.asyncio
async def test_cooldown_skips_failed_primary_and_never_calls_unlisted_provider():
    ag = CountingFailProvider()
    glm = CountingOkProvider("glm")
    expensive = CountingOkProvider("expensive")
    m = ProviderManager(
        {"antigravity": ag, "glm": glm, "expensive": expensive},
        default="glm",
        fallback=[],
        cooldown_seconds=60.0,
    )
    r1 = await m.complete(
        [ChatMessage("user", "hi")],
        [],
        preferred="antigravity",
        fallback_override=["glm"],
    )
    assert r1.message.content == "from glm"
    assert ag.calls == 1
    assert glm.calls == 1
    assert expensive.calls == 0

    # Within 60s cooldown, antigravity must be skipped immediately
    r2 = await m.complete(
        [ChatMessage("user", "hi again")],
        [],
        preferred="antigravity",
        fallback_override=["glm"],
    )
    assert r2.message.content == "from glm"
    assert ag.calls == 1
    assert glm.calls == 2
    assert expensive.calls == 0


@pytest.mark.asyncio
async def test_all_fail_does_not_leak_to_unlisted_provider():
    ag = CountingFailProvider()
    expensive = CountingOkProvider("expensive")
    m = ProviderManager(
        {"antigravity": ag, "expensive": expensive},
        default="antigravity",
        fallback=[],
    )
    with pytest.raises(RuntimeError):
        await m.complete([ChatMessage("user", "hi")], [])
    assert expensive.calls == 0


@pytest.mark.asyncio
async def test_require_vision_prefers_vision_provider():
    chat_p = CountingOkProvider("chat-only", provider_type="chat")
    vlm_p = CountingOkProvider("vlm", provider_type="vision")
    m = ProviderManager(
        {"glm": chat_p, "vlm": vlm_p},
        default="glm",
        fallback=["vlm"],
    )
    r = await m.complete([ChatMessage("user", "see image")], [], require_vision=True)
    assert r.message.content == "from vlm"
    assert chat_p.calls == 0
    assert vlm_p.calls == 1


@pytest.mark.asyncio
async def test_require_vision_never_escapes_explicit_fallback_override():
    ag_p = CountingOkProvider("antigravity", provider_type="chat")
    glm_p = CountingOkProvider("glm", provider_type="chat")
    unlisted_vlm = CountingOkProvider("global-vlm", provider_type="vision")
    m = ProviderManager(
        {"antigravity": ag_p, "glm": glm_p, "global_vlm": unlisted_vlm},
        default="glm",
        fallback=["global_vlm"],
    )
    r = await m.complete(
        [ChatMessage("user", "see image")],
        [],
        preferred="antigravity",
        fallback_override=["glm"],
        require_vision=True,
    )
    assert r.message.content == "from antigravity"
    assert unlisted_vlm.calls == 0
    assert ag_p.calls == 1


@pytest.mark.asyncio
async def test_chat_fallback_uses_vision_helper_ocr_and_400_skips_cooldown():
    from lumina.llm.base import ChatResponse

    class Bad400Provider:
        provider_type = "multimodal"

        def __init__(self):
            self.calls = 0

        async def complete(self, messages, tools, max_tokens=2048):
            self.calls += 1
            err = RuntimeError("400 bad payload")
            err.status_code = 400
            raise err

    class VisionOcrProvider:
        provider_type = "vision"

        def __init__(self):
            self.calls = 0

        async def complete(self, messages, tools, max_tokens=2048):
            self.calls += 1
            return ChatResponse(ChatMessage("assistant", "截图报错：该主体已入驻，请更换手机号"), "stop")

    class ChatToolProvider:
        provider_type = "chat"

        def __init__(self):
            self.seen_messages = None

        async def complete(self, messages, tools, max_tokens=2048):
            self.seen_messages = messages
            return ChatResponse(ChatMessage("assistant", "请按FAQ手册处理主体已入驻"), "stop")

    bad400 = Bad400Provider()
    v_ocr = VisionOcrProvider()
    glm_chat = ChatToolProvider()
    m = ProviderManager(
        {"bad": bad400, "glm-vision": v_ocr, "glm": glm_chat},
        default="glm",
        fallback=[],
        cooldown_seconds=60.0,
    )
    mm_msg = ChatMessage(
        "user",
        [
            {"type": "text", "text": "这个怎么处理"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
        ],
    )
    resp = await m.complete(
        [mm_msg],
        [],
        preferred="bad",
        fallback_override=["glm-vision", "glm"],
        require_vision=True,
    )
    assert resp.message.content == "请按FAQ手册处理主体已入驻"
    # 1. 400 payload error must NOT put 'bad' into 60s outage cooldown
    assert "bad" not in m._cooldown_until
    # 2. Text-only 'glm' received plain-text string enriched with glm-vision OCR!
    assert v_ocr.calls == 1
    assert isinstance(glm_chat.seen_messages[-1].content, str)
    assert "该主体已入驻" in glm_chat.seen_messages[-1].content


def test_get_embedding_config_returns_api_key(monkeypatch):
    from lumina.llm.provider_manager import get_embedding_config

    monkeypatch.setenv("TEST_EMB_KEY", "emb-secret-123")
    cfg = {
        "providers": [
            {
                "id": "emb",
                "type": "embedding",
                "base_url": "https://api.example.com/v1",
                "model": "text-embedding-3-small",
                "api_key": "${TEST_EMB_KEY}",
            }
        ]
    }
    assert get_embedding_config(cfg) == (
        "https://api.example.com/v1",
        "text-embedding-3-small",
        "emb-secret-123",
    )
