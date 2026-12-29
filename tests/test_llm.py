import json

from lumina.llm.base import ChatMessage, ToolCall
from lumina.llm.openai_compat import OpenAICompatProvider


def _provider():
    return OpenAICompatProvider(
        api_key="k", base_url="https://api.deepseek.com", model="deepseek-flash"
    )


def test_to_openai_assistant_with_tool_call():
    p = _provider()
    m = ChatMessage(
        role="assistant",
        content="",
        tool_calls=[ToolCall(id="c1", name="calc", arguments={"a": 1, "b": 2})],
    )
    out = p._to_openai(m)
    assert out["role"] == "assistant"
    assert out["tool_calls"][0]["function"]["name"] == "calc"
    assert out["tool_calls"][0]["function"]["arguments"] == json.dumps({"a": 1, "b": 2})


def test_to_openai_tool_message():
    p = _provider()
    out = p._to_openai(ChatMessage(role="tool", content="42", tool_call_id="c1"))
    assert out == {"role": "tool", "content": "42", "tool_call_id": "c1"}


def test_to_openai_plain_user_message():
    p = _provider()
    out = p._to_openai(ChatMessage(role="user", content="hi"))
    assert out == {"role": "user", "content": "hi"}


import pytest
from types import SimpleNamespace


@pytest.mark.asyncio
async def test_malformed_tool_json_captured_in_raw_error(monkeypatch):
    p = _provider()

    async def fake_create(**kwargs):
        tc = SimpleNamespace(
            id="call_bad",
            function=SimpleNamespace(name="get_weather", arguments='{"location": "重庆"'),
        )
        msg = SimpleNamespace(content="", tool_calls=[tc])
        choice = SimpleNamespace(message=msg, finish_reason="tool_calls")
        return SimpleNamespace(choices=[choice])

    monkeypatch.setattr(p._client.chat.completions, "create", fake_create)
    resp = await p.complete([ChatMessage(role="user", content="重庆天气")], [])
    assert len(resp.message.tool_calls) == 1
    call = resp.message.tool_calls[0]
    assert call.name == "get_weather"
    assert call.arguments == {}
    assert call.raw_error is not None
    assert "Invalid JSON" in call.raw_error


@pytest.mark.asyncio
async def test_embedding_client_openai_and_ollama_protocols(monkeypatch):
    from lumina.llm.embedding import EmbeddingClient

    captured = []

    class FakeResp:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self):
            return self._payload

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            captured.append((url, json, headers))
            if url.endswith("/embeddings"):
                return FakeResp(
                    200,
                    {"data": [{"index": 0, "embedding": [0.1, 0.2]}, {"index": 1, "embedding": [0.3, 0.4]}]},
                )
            return FakeResp(200, {"embeddings": [[0.5, 0.6]]})

    monkeypatch.setattr("httpx.AsyncClient", FakeAsyncClient)

    openai_emb = EmbeddingClient("https://api.openai.com/v1", "text-embedding-3-small", api_key="sk-test")
    vecs = await openai_emb.embed(["hello", "world"])
    assert vecs == [[0.1, 0.2], [0.3, 0.4]]
    assert captured[0][0] == "https://api.openai.com/v1/embeddings"
    assert captured[0][2]["Authorization"] == "Bearer sk-test"

    ollama_emb = EmbeddingClient("http://host.docker.internal:11434", "bge-m3", api_key="")
    vecs2 = await ollama_emb.embed(["你好"])
    assert vecs2 == [[0.5, 0.6]]
    assert captured[1][0] == "http://host.docker.internal:11434/api/embed"


def test_chat_only_provider_flattens_multimodal_list_content():
    chat_p = OpenAICompatProvider("k", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash", provider_type="chat")
    mm_p = OpenAICompatProvider("k", "http://host.docker.internal:8045/v1", "claude-sonnet-5-5-low", provider_type="multimodal")
    m = ChatMessage(
        role="user",
        content=[
            {"type": "text", "text": "[4869] 这个怎么处理"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
        ],
    )
    chat_payload = chat_p._to_openai(m)
    assert isinstance(chat_payload["content"], str)
    assert "[4869] 这个怎么处理" in chat_payload["content"]

    mm_payload = mm_p._to_openai(m)
    assert isinstance(mm_payload["content"], list)
