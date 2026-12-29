from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx

from lumina.tools.registry import Tool

_WMO_CODES: dict[int, str] = {
    0: "晴",
    1: "大部晴朗",
    2: "多云",
    3: "阴",
    45: "雾",
    48: "冻雾",
    51: "小毛毛雨",
    53: "中毛毛雨",
    55: "浓毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "冻雨",
    67: "强冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "雪粒",
    80: "阵雨",
    81: "中阵雨",
    82: "强阵雨",
    85: "小阵雪",
    86: "大阵雪",
    95: "雷阵雨",
    96: "雷阵雨伴小冰雹",
    99: "雷阵雨伴强冰雹",
}


def _wmo_text(code: Any) -> str:
    try:
        return _WMO_CODES.get(int(code), f"天气代码({code})")
    except (TypeError, ValueError):
        return "未知"


def _location_candidates(location: str) -> list[str]:
    """为复杂地名（如「重庆邮电大学（重庆市南岸区）」）生成由细到粗的检索候选词。"""
    raw = (location or "").strip()
    if not raw:
        return []
    parts = [p.strip() for p in re.split(r"[（()）,，、\s]+", raw) if p.strip()]
    candidates: list[str] = [raw]
    for p in parts:
        if p not in candidates:
            candidates.append(p)
    # 拆分「省/市 + 区/县」，例如「重庆市南岸区」->「南岸区」「重庆」
    for p in list(candidates):
        m = re.match(r"^(.{2,6}?)[省市](.{2,6}?[区县市])?$", p)
        if m:
            if m.group(2) and m.group(2) not in candidates:
                candidates.append(m.group(2))
            if m.group(1) and m.group(1) not in candidates:
                candidates.append(m.group(1))
    return candidates


def _open_meteo_weather(location: str, days: int = 3) -> dict | None:
    days = max(1, min(int(days or 3), 7))
    geo = None
    for q in _location_candidates(location):
        r = httpx.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": q, "count": 1, "language": "zh", "format": "json"},
            timeout=8.0,
        )
        r.raise_for_status()
        results = r.json().get("results") or []
        if results:
            geo = results[0]
            break
    if not geo:
        return None

    lat = geo["latitude"]
    lon = geo["longitude"]
    fr = httpx.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum",
            "timezone": "Asia/Shanghai",
            "forecast_days": days,
        },
        timeout=8.0,
    )
    fr.raise_for_status()
    data = fr.json()
    cur = data.get("current") or {}
    daily = data.get("daily") or {}
    dates = daily.get("time") or []
    forecast = []
    for i, d in enumerate(dates):
        forecast.append(
            {
                "date": d,
                "weather": _wmo_text((daily.get("weather_code") or [None])[i]),
                "temp_min_c": (daily.get("temperature_2m_min") or [None])[i],
                "temp_max_c": (daily.get("temperature_2m_max") or [None])[i],
                "rain_prob_pct": (daily.get("precipitation_probability_max") or [None])[i],
                "rain_mm": (daily.get("precipitation_sum") or [None])[i],
            }
        )
    place = " ".join(x for x in [geo.get("admin1"), geo.get("name")] if x)
    return {
        "source": "open-meteo",
        "location": place or location,
        "current": {
            "weather": _wmo_text(cur.get("weather_code")),
            "temp_c": cur.get("temperature_2m"),
            "feels_like_c": cur.get("apparent_temperature"),
            "humidity_pct": cur.get("relative_humidity_2m"),
            "wind_kmh": cur.get("wind_speed_10m"),
        },
        "daily": forecast,
    }


def _wttr_weather(location: str, days: int = 3) -> dict | None:
    days = max(1, min(int(days or 3), 3))
    for q in _location_candidates(location):
        r = httpx.get(
            f"https://wttr.in/{q}",
            params={"format": "j1", "lang": "zh"},
            timeout=10.0,
        )
        if r.status_code != 200:
            continue
        data = r.json()
        cur_list = data.get("current_condition") or []
        if not cur_list:
            continue
        cur = cur_list[0]
        desc_zh = ((cur.get("lang_zh") or [{}])[0]).get("value") or ((cur.get("weatherDesc") or [{}])[0]).get("value", "")
        forecast = []
        for w in (data.get("weather") or [])[:days]:
            forecast.append(
                {
                    "date": w.get("date"),
                    "temp_min_c": w.get("mintempC"),
                    "temp_max_c": w.get("maxtempC"),
                    "uv_index": w.get("uvIndex"),
                }
            )
        return {
            "source": "wttr.in",
            "location": q,
            "current": {
                "weather": desc_zh,
                "temp_c": cur.get("temp_C"),
                "feels_like_c": cur.get("FeelsLikeC"),
                "humidity_pct": cur.get("humidity"),
                "wind_kmh": cur.get("windspeedKmph"),
            },
            "daily": forecast,
        }
    return None


async def fetch_weather(arguments: dict) -> dict:
    location = (arguments.get("location") or "").strip()
    days = int(arguments.get("days") or 3)
    if not location:
        return {"error": "请提供要查询的城市或地区名"}
    errors: list[str] = []
    for fn in (_open_meteo_weather, _wttr_weather):
        try:
            res = await asyncio.to_thread(fn, location, days)
            if res:
                return res
        except Exception as e:  # noqa: BLE001
            errors.append(f"{fn.__name__}: {e}")
    return {"error": f"未能获取「{location}」的天气信息" + (f"（{'; '.join(errors)}）" if errors else "")}


def get_weather_tool() -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        return await fetch_weather(arguments)

    return Tool(
        name="get_weather",
        description="查询指定城市或地区的实时天气及未来几天预报（含高低温、降水概率、湿度、风速）。查天气时优先使用本工具。",
        parameters={
            "type": "object",
            "properties": {
                "location": {"type": "string", "description": "城市或区县名，如「重庆」「重庆南岸区」「北京」"},
                "days": {"type": "integer", "description": "预报天数（1-7，默认 3）"},
            },
            "required": ["location"],
        },
        risk="safe",
        category="搜索",
        run_func=run,
    )
