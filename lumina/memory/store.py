from __future__ import annotations

import asyncio
import time

import aiosqlite

from lumina.llm.base import ChatMessage

_EXTRA_COLUMNS = {
    "user_id": "INTEGER",
    "sender_name": "TEXT DEFAULT ''",
    "message_id": "INTEGER",
    "reply_to_id": "INTEGER",
    "is_ambient": "INTEGER DEFAULT 0",
    "tool_summary": "TEXT DEFAULT ''",
}


class MemoryStore:
    def __init__(self, db_path: str):
        self._db_path = db_path
        self._db: aiosqlite.Connection | None = None
        self._init_lock = asyncio.Lock()

    async def _conn(self) -> aiosqlite.Connection:
        if self._db is not None:
            return self._db
        async with self._init_lock:
            if self._db is not None:
                return self._db
            conn_ctx = aiosqlite.connect(self._db_path)
            conn_ctx.daemon = True
            conn = await conn_ctx
            await conn.execute("PRAGMA journal_mode=WAL")
            await conn.execute("PRAGMA synchronous=NORMAL")
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS messages ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "scope TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL,"
                "ts INTEGER NOT NULL,"
                "user_id INTEGER, sender_name TEXT DEFAULT '',"
                "message_id INTEGER, reply_to_id INTEGER,"
                "is_ambient INTEGER DEFAULT 0, tool_summary TEXT DEFAULT '')"
            )
            cur = await conn.execute("PRAGMA table_info(messages)")
            existing_cols = {row[1] for row in await cur.fetchall()}
            for col, col_def in _EXTRA_COLUMNS.items():
                if col not in existing_cols:
                    await conn.execute(
                        f"ALTER TABLE messages ADD COLUMN {col} {col_def}"
                    )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_scope_id ON messages(scope, id)"
            )
            await conn.commit()
            self._db = conn
            return conn

    async def close(self) -> None:
        async with self._init_lock:
            if self._db is not None:
                await self._db.close()
                self._db = None

    async def append(
        self,
        scope: str,
        role: str,
        content: str,
        *,
        user_id: int | None = None,
        sender_name: str = "",
        message_id: int | None = None,
        reply_to_id: int | None = None,
        is_ambient: bool = False,
        tool_summary: str = "",
    ) -> None:
        conn = await self._conn()
        await conn.execute(
            "INSERT INTO messages "
            "(scope, role, content, ts, user_id, sender_name, message_id, reply_to_id, is_ambient, tool_summary) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                scope,
                role,
                content,
                int(time.time()),
                user_id,
                sender_name or "",
                message_id,
                reply_to_id,
                1 if is_ambient else 0,
                tool_summary or "",
            ),
        )
        await conn.commit()

    async def recent(
        self, scope: str, limit: int = 20, max_chars: int = 8000
    ) -> list[ChatMessage]:
        conn = await self._conn()
        cur = await conn.execute(
            "SELECT role, content, COALESCE(tool_summary, '') FROM messages "
            "WHERE scope = ? AND COALESCE(is_ambient, 0) = 0 "
            "ORDER BY id DESC LIMIT ?",
            (scope, limit),
        )
        rows = await cur.fetchall()
        # 从最新往旧裁剪字符预算，至少保留最近 2 条以保证当前轮完整
        kept: list[ChatMessage] = []
        used = 0
        for idx, (role, content, tool_sum) in enumerate(rows):
            text = content or ""
            if tool_sum:
                text = f"{text}\n[上轮工具摘要: {tool_sum}]"
            if idx >= 2 and max_chars > 0 and used + len(text) > max_chars:
                break
            kept.append(ChatMessage(role=role, content=text))
            used += len(text)
        kept.reverse()
        return kept

    async def recent_ambient(self, scope: str, limit: int = 15) -> list[dict]:
        """获取群最近聊天流（含未 @ 机器人的旁听消息与真实 message_id，按 message_id 自动去重）。"""
        conn = await self._conn()
        cur = await conn.execute(
            "SELECT id, role, content, ts, user_id, COALESCE(sender_name, ''), "
            "message_id, reply_to_id, COALESCE(is_ambient, 0) "
            "FROM messages WHERE scope = ? ORDER BY id DESC LIMIT ?",
            (scope, max(limit * 2, limit)),
        )
        raw_desc = await cur.fetchall()
        by_mid: dict[int, int] = {}
        dedup_desc = []
        for r in raw_desc:
            mid = r[6]
            is_amb = bool(r[8])
            if mid is not None:
                if mid in by_mid:
                    # Prefer non-ambient row if an earlier (older id) row is ambient
                    prev_idx = by_mid[mid]
                    if dedup_desc[prev_idx][8] and not is_amb:
                        dedup_desc[prev_idx] = r
                    continue
                by_mid[mid] = len(dedup_desc)
            dedup_desc.append(r)
            if len(dedup_desc) >= limit:
                break
        rows = list(reversed(dedup_desc))
        return [
            {
                "row_id": r[0],
                "role": r[1],
                "content": r[2],
                "ts": r[3],
                "user_id": r[4],
                "sender_name": r[5],
                "message_id": r[6],
                "reply_to_id": r[7],
                "is_ambient": bool(r[8]),
            }
            for r in rows
        ]

    async def recent_user_texts(
        self, scope: str, user_id: int, limit: int = 20
    ) -> list[str]:
        """仅读取指定 user_id 本人的近期发言（按 message_id 去重），用于后台精准画像抽取。"""
        conn = await self._conn()
        cur = await conn.execute(
            "SELECT content, message_id, COALESCE(is_ambient, 0) FROM messages "
            "WHERE scope = ? AND role = 'user' AND user_id = ? "
            "ORDER BY id DESC LIMIT ?",
            (scope, int(user_id), max(limit * 2, limit)),
        )
        raw_desc = await cur.fetchall()
        seen_mids: set[int] = set()
        dedup_desc: list[str] = []
        for content, mid, _is_amb in raw_desc:
            if not content:
                continue
            if mid is not None:
                if mid in seen_mids:
                    continue
                seen_mids.add(mid)
            dedup_desc.append(content)
            if len(dedup_desc) >= limit:
                break
        return list(reversed(dedup_desc))

    async def clear(self, scope: str) -> None:
        conn = await self._conn()
        await conn.execute("DELETE FROM messages WHERE scope = ?", (scope,))
        await conn.commit()

    async def scopes(self) -> list[str]:
        conn = await self._conn()
        cur = await conn.execute("SELECT DISTINCT scope FROM messages ORDER BY scope")
        rows = await cur.fetchall()
        return [r[0] for r in rows]
