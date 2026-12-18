from __future__ import annotations

import asyncio
import base64
import re
from functools import partial
from pathlib import Path

import httpx

from lumina.tools.registry import Tool

_client = None

_HEADERS_163 = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://music.163.com/",
}
_LRC_TS_RE = re.compile(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]")


async def _search_netease(keyword: str, limit: int = 5) -> list[dict]:
    async with httpx.AsyncClient(timeout=12.0, headers=_HEADERS_163) as hc:
        r = await hc.post(
            "http://music.163.com/api/search/get/web",
            data={"s": keyword, "limit": limit, "type": 1, "offset": 0},
            cookies={"appver": "2.0.2"},
        )
        r.raise_for_status()
        songs = ((r.json() or {}).get("result") or {}).get("songs") or []
    results = []
    for s in songs[:limit]:
        artists = "、".join(a.get("name", "") for a in (s.get("artists") or []))
        album = s.get("album") or {}
        results.append(
            {
                "source": "163",
                "id": str(s["id"]),
                "name": s.get("name", ""),
                "artists": artists,
                "album": album.get("name", ""),
                "cover_url": album.get("picUrl", ""),
                "duration_sec": int((s.get("duration") or 0) // 1000),
                "url": f"https://music.163.com/song?id={s['id']}",
            }
        )
    return results


async def _search_qq(keyword: str, limit: int = 5) -> list[dict]:
    payload = {
        "comm": {"ct": "19", "cv": "1859", "uin": "0"},
        "req": {
            "method": "DoSearchForQQMusicDesktop",
            "module": "music.search.SearchCgiService",
            "param": {"grp": 1, "num_per_page": limit, "page_num": 1, "query": keyword, "search_type": 0},
        },
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as hc:
            r = await hc.post("https://u.y.qq.com/cgi-bin/musicu.fcg", json=payload)
            if r.status_code != 200:
                return []
            body = (((r.json() or {}).get("req") or {}).get("data") or {}).get("body") or {}
            items = ((body.get("song") or {}).get("list")) or []
        results = []
        for s in items[:limit]:
            mid = s.get("mid") or ""
            sid = str(s.get("id") or mid)
            artists = "、".join(a.get("name", "") for a in (s.get("singer") or []))
            alb = s.get("album") or {}
            pmid = alb.get("mid") or ""
            cover = f"https://y.gtimg.cn/music/photo_new/T002R300x300M000{pmid}.jpg" if pmid else ""
            results.append(
                {
                    "source": "qq",
                    "id": sid,
                    "mid": mid,
                    "name": s.get("name", ""),
                    "artists": artists,
                    "album": alb.get("name", ""),
                    "cover_url": cover,
                    "duration_sec": int(s.get("interval") or 0),
                    "url": f"https://y.qq.com/n/ryqq/songDetail/{mid}" if mid else "",
                }
            )
        return results
    except Exception:  # noqa: BLE001
        return []


async def _fetch_163_detail_cover(song_id: str) -> dict:
    try:
        async with httpx.AsyncClient(timeout=10.0, headers=_HEADERS_163) as hc:
            r = await hc.get(f"http://music.163.com/api/song/detail/?id={song_id}&ids=[{song_id}]")
            if r.status_code == 200:
                songs = (r.json() or {}).get("songs") or []
                if songs:
                    s = songs[0]
                    alb = s.get("album") or {}
                    return {
                        "name": s.get("name", ""),
                        "artists": "、".join(a.get("name", "") for a in (s.get("artists") or [])),
                        "cover_url": alb.get("picUrl", ""),
                    }
    except Exception:  # noqa: BLE001
        pass
    return {}


async def _fetch_163_lyrics_and_comments(song_id: str) -> dict:
    lyrics_text = ""
    hot_comments: list[str] = []
    async with httpx.AsyncClient(timeout=10.0, headers=_HEADERS_163) as hc:
        try:
            rl = await hc.get(f"http://music.163.com/api/song/lyric?id={song_id}&lv=1&kv=1&tv=-1")
            if rl.status_code == 200:
                raw_lrc = ((rl.json() or {}).get("lrc") or {}).get("lyric") or ""
                lines = [_LRC_TS_RE.sub("", ln).strip() for ln in raw_lrc.splitlines()]
                lyrics_text = "\n".join(ln for ln in lines if ln)[:1200]
        except Exception:  # noqa: BLE001
            pass

        try:
            rc = await hc.get(f"http://music.163.com/api/v1/resource/comments/R_SO_4_{song_id}?limit=3")
            if rc.status_code == 200:
                data = rc.json() or {}
                for c in (data.get("hotComments") or data.get("comments") or [])[:3]:
                    content = (c.get("content") or "").strip().replace("\n", " ")
                    user = ((c.get("user") or {}).get("nickname") or "").strip()
                    if content:
                        hot_comments.append(f"{user}: {content}" if user else content)
        except Exception:  # noqa: BLE001
            pass
    return {"lyrics": lyrics_text, "hot_comments": hot_comments}


async def _fetch_playable_mp3_bytes(song_id: str) -> bytes | None:
    # 1) Try NetEase direct outer audio URL first
    try:
        async with httpx.AsyncClient(timeout=20.0, headers=_HEADERS_163, follow_redirects=True) as hc:
            r = await hc.get(f"https://music.163.com/song/media/outer/url?id={song_id}.mp3")
            ctype = (r.headers.get("content-type") or "").lower()
            if r.status_code == 200 and len(r.content) > 16384 and "text/html" not in ctype:
                return r.content
    except Exception:  # noqa: BLE001
        pass

    return None


async def _send_segments(context: dict, segments: list[dict]) -> None:
    if not _client:
        return
    if context.get("group_id"):
        await _client.call_action("send_group_msg", {"group_id": context["group_id"], "message": segments})
    elif context.get("user_id"):
        await _client.call_action("send_private_msg", {"user_id": context["user_id"], "message": segments})


class Plugin:
    def register(self, registry, context: dict | None = None):
        global _client
        ctx = context or {}
        _client = ctx.get("client")

        registry.add(self._search_tool())
        registry.add(self._lyrics_tool())
        registry.add(self._play_tool())

    def _search_tool(self) -> Tool:
        async def run(arguments: dict, context: dict | None = None) -> dict:
            keyword = (arguments.get("keyword") or "").strip()
            source = (arguments.get("source") or "all").strip().lower()
            limit = max(1, min(10, int(arguments.get("limit", 5))))
            if not keyword:
                return {"error": "请提供搜索关键词"}

            items: list[dict] = []
            if source in ("all", "163", "netease"):
                try:
                    items.extend(await _search_netease(keyword, limit=limit))
                except Exception:  # noqa: BLE001
                    pass
            if source in ("all", "qq") and len(items) < limit:
                items.extend(await _search_qq(keyword, limit=limit))
            return {"keyword": keyword, "count": len(items), "songs": items[:limit]}

        return Tool(
            name="music_search",
            description="多音源直接点歌搜索（支持网易云音乐、QQ音乐），返回歌曲 ID、歌手、专辑封面和链接。",
            parameters={
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "歌名或歌手关键词"},
                    "source": {"type": "string", "description": "all | 163 | qq，默认 all"},
                    "limit": {"type": "integer", "description": "返回数量，默认 5"},
                },
                "required": ["keyword"],
            },
            risk="safe",
            category="娱乐",
            run_func=run,
        )

    def _lyrics_tool(self) -> Tool:
        async def run(arguments: dict, context: dict | None = None) -> dict:
            song_id = str(arguments.get("song_id") or "").strip()
            song_name = str(arguments.get("song_name") or "").strip()
            if not song_id and song_name:
                found = await _search_netease(song_name, limit=1)
                if found:
                    song_id = found[0]["id"]
            if not song_id:
                return {"error": "未找到歌曲"}
            data = await _fetch_163_lyrics_and_comments(song_id)
            return {"song_id": song_id, **data}

        return Tool(
            name="music_lyrics",
            description="获取指定歌曲的歌词和网易云热门评论。",
            parameters={
                "type": "object",
                "properties": {
                    "song_name": {"type": "string", "description": "歌名"},
                    "song_id": {"type": "string", "description": "网易云歌曲 ID（可选）"},
                },
                "required": [],
            },
            risk="safe",
            category="娱乐",
            run_func=run,
        )

    def _play_tool(self) -> Tool:
        async def run(arguments: dict, context: dict | None = None) -> dict:
            song_name = (arguments.get("song_name") or "").strip()
            song_id = str(arguments.get("song_id") or "").strip()
            mode = (arguments.get("mode") or "auto").strip().lower()  # auto | voice | card
            ctx = context or {}

            song_info: dict = {}
            if not song_id and song_name:
                hits = await _search_netease(song_name, limit=1)
                if hits:
                    song_info = hits[0]
                    song_id = song_info["id"]
                else:
                    qq_hits = await _search_qq(song_name, limit=1)
                    if qq_hits:
                        song_info = qq_hits[0]
                        song_id = song_info["id"]

            if not song_id:
                return {"error": f"没找到歌曲「{song_name}」"}

            if not song_info and song_id.isdigit():
                song_info = await _fetch_163_detail_cover(song_id)
                song_info.setdefault("source", "163")
                song_info.setdefault("id", song_id)
                song_info.setdefault("url", f"https://music.163.com/song?id={song_id}")

            title = song_info.get("name") or song_name or song_id
            artists = song_info.get("artists") or ""
            cover_url = song_info.get("cover_url") or ""
            source = song_info.get("source") or "163"
            meta = await _fetch_163_lyrics_and_comments(song_id) if source == "163" else {"hot_comments": []}
            hot = (meta.get("hot_comments") or [""])[0]

            # 1) Try native QQ music card if explicitly requested
            if mode == "card" and _client:
                try:
                    await _send_segments(ctx, [{"type": "music", "data": {"type": source, "id": song_id}}])
                    return {"ok": True, "mode": "card", "song_id": song_id, "name": title, "artists": artists}
                except Exception:  # noqa: BLE001
                    pass

            # 2) Build rich card message (cover + title + hot comment + link)
            card_segs: list[dict] = []
            if cover_url:
                card_segs.append({"type": "image", "data": {"file": cover_url}})
            text_lines = [f"🎵 《{title}》" + (f" - {artists}" if artists else "")]
            if hot:
                text_lines.append(f"💬 热评：{hot[:100]}")
            if song_info.get("url"):
                text_lines.append(f"🔗 {song_info['url']}")
            card_segs.append({"type": "text", "data": {"text": "\n".join(text_lines)}})
            await _send_segments(ctx, card_segs)

            # 3) Send playable audio via base64:// record (auto / voice mode)
            audio_sent = False
            if mode in ("auto", "voice"):
                mp3_bytes = await _fetch_playable_mp3_bytes(song_id)
                if mp3_bytes:
                    b64 = base64.b64encode(mp3_bytes).decode("ascii")
                    await _send_segments(ctx, [{"type": "record", "data": {"file": f"base64://{b64}"}}])
                    audio_sent = True

            return {
                "ok": True,
                "song_id": song_id,
                "name": title,
                "artists": artists,
                "audio_sent": audio_sent,
                "hot_comment": hot,
            }

        return Tool(
            name="play_music",
            description="直接点歌播放原曲（非 AI 翻唱）。自动搜索网易云/QQ音乐，发送封面热评卡片并尝试发送原曲语音。",
            parameters={
                "type": "object",
                "properties": {
                    "song_name": {"type": "string", "description": "要点的歌曲名（可带歌手名）"},
                    "song_id": {"type": "string", "description": "歌曲 ID（可选）"},
                    "mode": {"type": "string", "description": "auto（图文卡片+原曲语音，默认）| voice | card"},
                },
                "required": ["song_name"],
            },
            risk="safe",
            category="娱乐",
            run_func=run,
        )
