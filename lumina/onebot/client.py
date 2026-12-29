from __future__ import annotations

import asyncio
import contextlib
import json
import logging

import httpx
import websockets

logger = logging.getLogger("lumina")


class OneBotClient:
    def __init__(
        self,
        http_url: str,
        ws_url: str,
        http_token: str = "",
        ws_token: str = "",
        reverse_host: str = "0.0.0.0",
        reverse_port: int = 8080,
    ):
        self.http_url = http_url.rstrip("/")
        self.ws_url = ws_url
        self.http_token = http_token
        self.ws_token = ws_token
        self.reverse_host = reverse_host
        self.reverse_port = reverse_port
        self._http = httpx.AsyncClient(base_url=self.http_url, timeout=30.0)
        self._on_event = None
        self._scope_locks: dict[str, asyncio.Lock] = {}

    def _headers(self) -> dict:
        if self.http_token:
            return {"Authorization": f"Bearer {self.http_token}"}
        return {}

    async def call_action(self, action: str, params: dict) -> dict:
        resp = await self._http.post(f"/{action}", json=params, headers=self._headers())
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") != "ok":
            raise RuntimeError(f"onebot action {action} failed: {data}")
        return data.get("data", data)

    def _lock_for(self, item: dict) -> asyncio.Lock:
        gid = item.get("group_id")
        key = f"g:{gid}" if gid else f"u:{item.get('user_id', 'sys')}"
        if len(self._scope_locks) > 512:
            self._scope_locks = {
                k: v for k, v in self._scope_locks.items() if v.locked()
            }
        lock = self._scope_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._scope_locks[key] = lock
        return lock

    async def serve_ws(
        self, on_event, host: str | None = None, port: int | None = None
    ) -> None:
        """反向 WS 事件接收：按会话（群/私聊）加锁保序，不同群之间全并发互不阻塞。"""
        self._on_event = on_event
        host = host or self.reverse_host
        port = port or self.reverse_port
        inflight: set[asyncio.Task] = set()

        async def _dispatch(item: dict) -> None:
            lock = self._lock_for(item)
            async with lock:
                try:
                    result = self._on_event(item)
                    if asyncio.iscoroutine(result):
                        await result
                except Exception as e:  # noqa: BLE001
                    logger.exception("ws event dispatch error: %s", e)

        async def handler(ws):
            try:
                async for raw in ws:
                    data = json.loads(raw)
                    items = data if isinstance(data, list) else [data]
                    for item in items:
                        if isinstance(item, dict) and item.get("post_type") and self._on_event:
                            t = asyncio.create_task(_dispatch(item))
                            inflight.add(t)
                            t.add_done_callback(inflight.discard)
            except websockets.ConnectionClosed:
                pass

        try:
            async with websockets.serve(handler, host, port):
                await asyncio.Future()
        finally:
            for t in list(inflight):
                t.cancel()
            if inflight:
                with contextlib.suppress(Exception):
                    await asyncio.gather(*inflight, return_exceptions=True)

    async def aclose(self) -> None:
        await self._http.aclose()
