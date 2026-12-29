import pytest

from lumina.agent.websearch import search, web_search_tool


def test_web_search_tool_shape():
    t = web_search_tool()
    d = t.to_openai()
    assert d["function"]["name"] == "web_search"
    assert "query" in d["function"]["parameters"]["required"]


@pytest.mark.asyncio
async def test_search_empty_query():
    r = await search({"query": ""})
    assert "error" in r


@pytest.mark.asyncio
async def test_search_falls_back_to_ddg_when_tavily_fails(monkeypatch):
    def fail_tavily(query, api_key, max_results=5):
        raise RuntimeError("Client error '432 ' for url https://api.tavily.com/search")

    def fake_ddg(query, max_results=5):
        return [{"title": "重庆天气", "url": "https://example.com", "snippet": "多云 12°C"}]

    monkeypatch.setattr("lumina.agent.websearch._tavily_search", fail_tavily)
    monkeypatch.setattr("lumina.agent.websearch._ddg_search", fake_ddg)

    r = await search({"query": "重庆南岸区天气"}, tavily_api_key="tvly-test")
    assert r["results"] == [{"title": "重庆天气", "url": "https://example.com", "snippet": "多云 12°C"}]
