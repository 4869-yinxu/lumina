from __future__ import annotations

import math

from lumina.llm.embedding import EmbeddingClient


class ToolRetriever:
    """基于向量缓存的语义工具检索（先过工作区/权限过滤，再对候选集做 Top-K 披露）。"""

    def __init__(
        self,
        client_or_url: EmbeddingClient | str,
        model: str = "bge-m3",
        api_key: str = "",
    ):
        if isinstance(client_or_url, EmbeddingClient):
            self.client = client_or_url
        else:
            self.client = EmbeddingClient(client_or_url, model, api_key=api_key)
        # cache key: (tool_name, description) -> normalized embedding vector
        self._cache: dict[tuple[str, str], list[float]] = {}
        self._indexed_tools: list = []

    @staticmethod
    def _norm(v: list[float]) -> list[float]:
        n = math.sqrt(sum(x * x for x in v))
        return [x / n for x in v] if n else v

    def mark_dirty(self) -> None:
        """工具列表变更时的轻量通知钩子；增量向量缓存保留未变工具，避免重复全量请求。"""
        return None

    def clear_cache(self) -> None:
        self._cache.clear()
        self._indexed_tools = []

    async def _ensure_cached(self, tools: list) -> None:
        missing = []
        missing_keys = []
        for t in tools:
            key = (t.name, t.description)
            if key not in self._cache:
                missing_keys.append(key)
                missing.append(f"{t.name} {t.description}")
        if missing:
            vecs = await self.client.embed(missing)
            for key, vec in zip(missing_keys, vecs):
                self._cache[key] = self._norm(vec)

    async def build_index(self, tools: list) -> None:
        self._indexed_tools = list(tools)
        await self._ensure_cached(self._indexed_tools)

    async def select_from(self, candidates: list, query: str, k: int = 10) -> list[str]:
        if not candidates or not (query or "").strip():
            return []
        await self._ensure_cached(candidates)
        q_vecs = await self.client.embed([query])
        if not q_vecs:
            return []
        q = self._norm(q_vecs[0])
        scores = []
        for t in candidates:
            vec = self._cache.get((t.name, t.description))
            if not vec:
                continue
            score = sum(a * b for a, b in zip(q, vec))
            scores.append((score, t.name))
        scores.sort(reverse=True)
        return [name for _, name in scores[:k]]

    async def select(self, query: str, k: int = 10) -> list[str]:
        return await self.select_from(self._indexed_tools, query, k=k)
