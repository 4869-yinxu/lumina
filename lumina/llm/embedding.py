from __future__ import annotations

import httpx


class EmbeddingClient:
    """兼容 OpenAI `/v1/embeddings`（带 Bearer Key）与 Ollama `/api/embed` 的双协议向量客户端。"""

    def __init__(self, base_url: str, model: str, api_key: str = "", timeout: float = 30.0):
        self.base_url = (base_url or "").rstrip("/")
        self.model = model
        self.api_key = api_key or ""
        self.timeout = timeout

    def _prefers_openai(self) -> bool:
        return bool(self.api_key) or self.base_url.endswith("/v1") or "/v1/" in self.base_url

    def _openai_url(self) -> str:
        if self.base_url.endswith("/embeddings"):
            return self.base_url
        if self.base_url.endswith("/v1"):
            return f"{self.base_url}/embeddings"
        return f"{self.base_url}/v1/embeddings"

    async def _embed_openai(self, client: httpx.AsyncClient, texts: list[str]) -> list[list[float]]:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        r = await client.post(
            self._openai_url(),
            json={"model": self.model, "input": texts},
            headers=headers,
        )
        r.raise_for_status()
        items = sorted(r.json().get("data") or [], key=lambda x: x.get("index", 0))
        return [item["embedding"] for item in items]

    async def _embed_ollama(self, client: httpx.AsyncClient, texts: list[str]) -> list[list[float]]:
        r = await client.post(
            f"{self.base_url}/api/embed",
            json={"model": self.model, "input": texts},
        )
        if r.status_code == 404:
            return await self._embed_openai(client, texts)
        r.raise_for_status()
        return r.json()["embeddings"]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            if self._prefers_openai():
                return await self._embed_openai(client, texts)
            return await self._embed_ollama(client, texts)
