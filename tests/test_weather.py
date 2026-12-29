import pytest

from lumina.agent.weather import _location_candidates, fetch_weather, get_weather_tool


def test_get_weather_tool_shape():
    t = get_weather_tool()
    d = t.to_openai()
    assert d["function"]["name"] == "get_weather"
    assert "location" in d["function"]["parameters"]["required"]


def test_location_candidates_extracts_city_and_district():
    cands = _location_candidates("重庆邮电大学（重庆市南岸区）")
    assert "重庆" in cands
    assert "南岸区" in cands


@pytest.mark.asyncio
async def test_fetch_weather_empty_location():
    r = await fetch_weather({"location": ""})
    assert "error" in r


@pytest.mark.asyncio
async def test_fetch_weather_falls_back_to_wttr(monkeypatch):
    def fail_open_meteo(location, days=3):
        raise RuntimeError("open-meteo timeout")

    def fake_wttr(location, days=3):
        return {"source": "wttr.in", "location": location, "current": {"temp_c": "12"}, "daily": []}

    monkeypatch.setattr("lumina.agent.weather._open_meteo_weather", fail_open_meteo)
    monkeypatch.setattr("lumina.agent.weather._wttr_weather", fake_wttr)

    r = await fetch_weather({"location": "重庆"})
    assert r["source"] == "wttr.in"
    assert r["current"]["temp_c"] == "12"
