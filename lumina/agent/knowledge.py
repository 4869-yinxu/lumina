from __future__ import annotations

import asyncio
import re
import time

import aiosqlite

from lumina.tools.registry import Tool

_LEVEL_RANK = {"user": 0, "vip": 1, "svip": 2, "developer": 3}


def _extract_search_units(q: str) -> tuple[list[str], list[str]]:
    """切分查询词与中文二元组（2-gram），使多关键词与自然语言中文检索无需外部扩展即可高召回命中。"""
    raw_tokens = [t.strip().lower() for t in re.split(r"[\s,，。！？、;；:：()（）]+", q or "") if t.strip()]
    bigrams: list[str] = []
    for tok in raw_tokens:
        cjk_runs = re.findall(r"[\u4e00-\u9fff]{2,}", tok)
        for run in cjk_runs:
            for i in range(len(run) - 1):
                bg = run[i : i + 2]
                if bg not in bigrams:
                    bigrams.append(bg)
        ascii_words = re.findall(r"[a-z0-9_.-]{2,}", tok)
        for w in ascii_words:
            if w not in bigrams:
                bigrams.append(w)
    return raw_tokens, bigrams


class KnowledgeBase:
    def __init__(self, db_path: str):
        self._db_path = db_path
        self._db: aiosqlite.Connection | None = None
        self._fts_enabled = False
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
                "CREATE TABLE IF NOT EXISTS kb_docs("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, namespace TEXT NOT NULL,"
                "text TEXT NOT NULL, created_at INTEGER NOT NULL)"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_kb_ns ON kb_docs(namespace, id)"
            )
            try:
                await conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS kb_docs_fts "
                    "USING fts5(text, namespace UNINDEXED, tokenize='unicode61')"
                )
                self._fts_enabled = True
                cur = await conn.execute("SELECT COUNT(*) FROM kb_docs_fts")
                fts_count = (await cur.fetchone())[0]
                if fts_count == 0:
                    await conn.execute(
                        "INSERT INTO kb_docs_fts(rowid, text, namespace) "
                        "SELECT id, text, namespace FROM kb_docs"
                    )
            except Exception:  # noqa: BLE001
                self._fts_enabled = False
            await conn.commit()
            self._db = conn
            return conn

    async def close(self) -> None:
        async with self._init_lock:
            if self._db is not None:
                await self._db.close()
                self._db = None

    async def add(self, namespace: str, text: str) -> dict:
        conn = await self._conn()
        now = int(time.time())
        cur = await conn.execute(
            "INSERT INTO kb_docs(namespace, text, created_at) VALUES (?,?,?)",
            (namespace, text, now),
        )
        doc_id = cur.lastrowid
        if self._fts_enabled:
            await conn.execute(
                "INSERT INTO kb_docs_fts(rowid, text, namespace) VALUES (?,?,?)",
                (doc_id, text, namespace),
            )
        await conn.commit()
        return {"added": True, "id": doc_id, "namespace": namespace}

    async def query_multi(
        self, namespaces: list[str], q: str, limit: int = 5
    ) -> list[dict]:
        ns_list = [ns for ns in namespaces if ns]
        if not ns_list:
            return []
        q_clean = (q or "").strip()
        if not q_clean:
            return []
        conn = await self._conn()
        placeholders = ",".join("?" for _ in ns_list)
        scored: dict[int, tuple[float, str, str]] = {}

        tokens, bigrams = _extract_search_units(q_clean)
        if self._fts_enabled and tokens:
            fts_terms = [re.sub(r'["\'*^()\-:]', " ", t).strip() for t in tokens]
            fts_terms = [f'"{t}"' for t in fts_terms if t]
            if fts_terms:
                fts_expr = " OR ".join(fts_terms)
                try:
                    cur = await conn.execute(
                        f"SELECT rowid, namespace, text, bm25(kb_docs_fts) "
                        f"FROM kb_docs_fts WHERE kb_docs_fts MATCH ? AND namespace IN ({placeholders}) "
                        f"LIMIT ?",
                        (fts_expr, *ns_list, limit * 3),
                    )
                    for rowid, ns, txt, rank in await cur.fetchall():
                        scored[int(rowid)] = (10.0 - float(rank or 0.0), ns, txt)
                except Exception:  # noqa: BLE001
                    pass

        # 中文二元组 + 关键词 SQL LIKE 预过滤打分（突破 300 条硬上限，同时解决连续中文无空格分词与多词查询）
        like_units = [q_clean.lower(), *tokens[:6], *bigrams[:12]]
        like_units = [
            u.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            for u in dict.fromkeys(like_units)
            if u
        ]
        if like_units:
            like_clause = " OR ".join("LOWER(text) LIKE ? ESCAPE '\\'" for _ in like_units)
            like_params = [f"%{u}%" for u in like_units]
            cur = await conn.execute(
                f"SELECT id, namespace, text FROM kb_docs "
                f"WHERE namespace IN ({placeholders}) AND ({like_clause}) "
                f"ORDER BY id DESC LIMIT 1000",
                (*ns_list, *like_params),
            )
        else:
            cur = await conn.execute(
                f"SELECT id, namespace, text FROM kb_docs WHERE namespace IN ({placeholders}) "
                f"ORDER BY id DESC LIMIT 500",
                tuple(ns_list),
            )
        q_lower = q_clean.lower()
        for doc_id, ns, txt in await cur.fetchall():
            low = (txt or "").lower()
            score = scored.get(doc_id, (0.0, ns, txt))[0]
            if q_lower in low:
                score += 8.0
            for tok in tokens:
                if tok and tok in low:
                    score += 3.0
            for bg in bigrams:
                if bg in low:
                    score += 1.0
            if score > 0:
                scored[int(doc_id)] = (score, ns, txt)

        ranked = sorted(
            scored.items(), key=lambda item: (item[1][0], item[0]), reverse=True
        )[:limit]
        return [
            {"id": doc_id, "namespace": ns, "text": txt}
            for doc_id, (_, ns, txt) in ranked
        ]

    async def query(self, namespace: str, q: str, limit: int = 5) -> list[dict]:
        hits = await self.query_multi([namespace], q, limit=limit)
        return [{"id": h["id"], "text": h["text"]} for h in hits]

    async def list_docs(self, namespace: str, limit: int = 50) -> list[dict]:
        conn = await self._conn()
        cur = await conn.execute(
            "SELECT id, text FROM kb_docs WHERE namespace=? ORDER BY id DESC LIMIT ?",
            (namespace, limit),
        )
        rows = await cur.fetchall()
        return [{"id": r[0], "text": r[1]} for r in rows]

    async def delete(self, namespace: str, doc_id: int) -> dict:
        conn = await self._conn()
        cur = await conn.execute(
            "DELETE FROM kb_docs WHERE id=? AND namespace=?", (doc_id, namespace)
        )
        if cur.rowcount and self._fts_enabled:
            await conn.execute("DELETE FROM kb_docs_fts WHERE rowid=?", (doc_id,))
        await conn.commit()
        return {"deleted": bool(cur.rowcount), "id": doc_id}

    async def delete_any(self, doc_id: int) -> bool:
        conn = await self._conn()
        cur = await conn.execute("DELETE FROM kb_docs WHERE id=?", (doc_id,))
        if self._fts_enabled:
            await conn.execute("DELETE FROM kb_docs_fts WHERE rowid=?", (doc_id,))
        await conn.commit()
        return bool(cur.rowcount)

    async def update(self, doc_id: int, text: str, namespace: str | None = None) -> dict:
        conn = await self._conn()
        if namespace is not None:
            await conn.execute(
                "UPDATE kb_docs SET text=?, namespace=? WHERE id=?",
                (text, namespace, doc_id),
            )
        else:
            await conn.execute(
                "UPDATE kb_docs SET text=? WHERE id=?",
                (text, doc_id),
            )
        if self._fts_enabled:
            cur = await conn.execute(
                "SELECT namespace, text FROM kb_docs WHERE id=?", (doc_id,)
            )
            row = await cur.fetchone()
            if row:
                await conn.execute("DELETE FROM kb_docs_fts WHERE rowid=?", (doc_id,))
                await conn.execute(
                    "INSERT INTO kb_docs_fts(rowid, text, namespace) VALUES (?,?,?)",
                    (doc_id, row[1], row[0]),
                )
        await conn.commit()
        return {"updated": True, "id": doc_id}

    async def all_docs(self, limit: int = 200) -> list[dict]:
        conn = await self._conn()
        cur = await conn.execute(
            "SELECT id, namespace, text FROM kb_docs ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = await cur.fetchall()
        return [{"id": r[0], "namespace": r[1], "text": r[2]} for r in rows]


def _user_ns(context: dict) -> str:
    return f"user:{context.get('user_id')}"


def _read_namespaces(context: dict, scope: str = "auto") -> list[str]:
    uid_ns = _user_ns(context)
    gid = context.get("group_id")
    ws_ns = context.get("kb_namespaces")
    if scope == "personal":
        return [uid_ns]
    if scope == "group":
        return [f"group:{gid}"] if gid else [uid_ns]
    if isinstance(ws_ns, list):
        return list(ws_ns)
    if gid:
        return [f"group:{gid}", uid_ns]
    return [uid_ns]


def kb_add_tool(kb: KnowledgeBase) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        ctx = context or {}
        scope = str(arguments.get("scope") or "personal").strip()
        if scope == "group":
            gid = ctx.get("group_id")
            if not gid:
                return {"error": "当前不在群聊中，无法写入群共享知识库"}
            rank = _LEVEL_RANK.get(str(ctx.get("level") or "user"), 0)
            if rank < _LEVEL_RANK["vip"]:
                return {"error": "写入群共享知识库需要 vip 及以上权限"}
            ns = f"group:{gid}"
        else:
            ns = _user_ns(ctx)
        return await kb.add(ns, arguments.get("text", ""))

    return Tool(
        name="kb_add",
        description="把一条信息存入知识库（scope='personal' 存个人知识库，scope='group' 存本群共享知识库）。",
        parameters={
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "要记住的内容"},
                "scope": {
                    "type": "string",
                    "description": "可选：personal（默认，个人知识库）或 group（本群共享知识库，需 vip+）",
                },
            },
            "required": ["text"],
        },
        risk="safe",
        category="知识库",
        run_func=run,
    )


def kb_query_tool(kb: KnowledgeBase) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        ctx = context or {}
        scope = str(arguments.get("scope") or "auto").strip()
        ns_list = _read_namespaces(ctx, scope=scope)
        return {"results": await kb.query_multi(ns_list, arguments.get("query", ""))}

    return Tool(
        name="kb_query",
        description="从本群共享知识库与你的个人知识库中检索相关内容（支持中文多关键词检索）。",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索关键词"},
                "scope": {
                    "type": "string",
                    "description": "可选：auto（默认，同时查本群与个人）、group 或 personal",
                },
            },
            "required": ["query"],
        },
        risk="safe",
        category="知识库",
        run_func=run,
    )


def kb_list_tool(kb: KnowledgeBase) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        ctx = context or {}
        scope = str(arguments.get("scope") or "personal").strip()
        ns = (
            f"group:{ctx.get('group_id')}"
            if scope == "group" and ctx.get("group_id")
            else _user_ns(ctx)
        )
        return {"namespace": ns, "docs": await kb.list_docs(ns)}

    return Tool(
        name="kb_list",
        description="列出个人知识库或本群共享知识库里的条目。",
        parameters={
            "type": "object",
            "properties": {
                "scope": {"type": "string", "description": "可选：personal（默认）或 group"},
            },
            "required": [],
        },
        risk="safe",
        category="知识库",
        run_func=run,
    )


def kb_delete_tool(kb: KnowledgeBase) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        ctx = context or {}
        scope = str(arguments.get("scope") or "personal").strip()
        if scope == "group":
            gid = ctx.get("group_id")
            if not gid:
                return {"error": "当前不在群聊中"}
            rank = _LEVEL_RANK.get(str(ctx.get("level") or "user"), 0)
            if rank < _LEVEL_RANK["vip"]:
                return {"error": "删除群共享知识库条目需要 vip 及以上权限"}
            ns = f"group:{gid}"
        else:
            ns = _user_ns(ctx)
        return await kb.delete(ns, int(arguments.get("id", 0)))

    return Tool(
        name="kb_delete",
        description="删除个人知识库或本群共享知识库里的一条记录。",
        parameters={
            "type": "object",
            "properties": {
                "id": {"type": "integer", "description": "条目 id（来自 kb_list）"},
                "scope": {"type": "string", "description": "可选：personal（默认）或 group"},
            },
            "required": ["id"],
        },
        risk="safe",
        category="知识库",
        run_func=run,
    )
