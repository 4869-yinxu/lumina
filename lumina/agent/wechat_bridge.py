from __future__ import annotations

import json
import time
from pathlib import Path

import httpx


class WeChatBridgeManager:
    """HTTP client talking to the decoupled host wechat-qa-gateway."""

    def __init__(
        self,
        data_dir: str | Path,
        default_url: str = "http://host.docker.internal:8788",
        default_token: str = "",
    ):
        self.data_dir = Path(data_dir)
        self.cfg_path = self.data_dir / "wechat_bridge_config.json"
        self.config = {
            "gateway_url": (default_url or "http://host.docker.internal:8788").rstrip("/"),
            "bridge_token": (default_token or "").strip(),
        }
        if self.cfg_path.exists():
            try:
                loaded = json.loads(self.cfg_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    if loaded.get("gateway_url"):
                        self.config["gateway_url"] = str(loaded["gateway_url"]).rstrip("/")
                    if loaded.get("bridge_token"):
                        self.config["bridge_token"] = str(loaded["bridge_token"]).strip()
            except Exception:  # noqa: BLE001
                pass

    def _save(self) -> None:
        self.cfg_path.parent.mkdir(parents=True, exist_ok=True)
        self.cfg_path.write_text(
            json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.config.get("bridge_token"):
            h["Authorization"] = f"Bearer {self.config['bridge_token']}"
        return h

    def public_local_config(self) -> dict:
        return {
            "gateway_url": self.config["gateway_url"],
            "has_bridge_token": bool(self.config.get("bridge_token")),
        }

    def update_local_config(self, patch: dict) -> dict:
        if patch.get("gateway_url"):
            self.config["gateway_url"] = str(patch["gateway_url"]).strip().rstrip("/")
        tok = (patch.get("bridge_token") or "").strip() if isinstance(patch.get("bridge_token"), str) else ""
        if tok:
            self.config["bridge_token"] = tok
        self._save()
        return self.public_local_config()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json_body: dict | None = None,
        timeout: float = 90.0,
    ) -> dict:
        url = f"{self.config['gateway_url']}{path}"
        async with httpx.AsyncClient(timeout=timeout) as hc:
            r = await hc.request(
                method,
                url,
                headers=self._headers(),
                params=params,
                json=json_body,
            )
            if r.status_code >= 400:
                try:
                    err = r.json()
                except Exception:  # noqa: BLE001
                    err = {"error": r.text or f"HTTP {r.status_code}"}
                return {"error": err.get("error") or err.get("detail") or f"HTTP {r.status_code}", "status_code": r.status_code}
            return r.json()

    async def check_health(self) -> dict:
        t0 = time.time()
        try:
            res = await self._request("GET", "/health", timeout=5.0)
            latency_ms = int((time.time() - t0) * 1000)
            if "error" in res:
                return {"online": False, "latency_ms": latency_ms, "error": res["error"]}
            return {"online": True, "latency_ms": latency_ms, **res}
        except Exception as e:  # noqa: BLE001
            return {
                "online": False,
                "latency_ms": int((time.time() - t0) * 1000),
                "error": str(e),
            }

    async def get_gateway_config(self) -> dict:
        return await self._request("GET", "/config", timeout=10.0)

    async def update_gateway_config(self, patch: dict) -> dict:
        return await self._request("PUT", "/config", json_body=patch, timeout=10.0)

    async def find_chats(self, query: str = "", limit: int = 10) -> dict:
        return await self._request(
            "GET", "/sessions/resolve", params={"q": query, "limit": limit}, timeout=20.0
        )

    async def summarize_chat(
        self,
        target: str,
        time_range: str = "today",
        start_time: str = "",
        end_time: str = "",
        focus_query: str = "",
        limit: int = 400,
    ) -> dict:
        return await self._request(
            "POST",
            "/qa/summarize",
            json_body={
                "target": target,
                "time_range": time_range,
                "start_time": start_time,
                "end_time": end_time,
                "focus_query": focus_query,
                "limit": limit,
            },
            timeout=120.0,
        )

    async def search_messages(
        self,
        keyword: str,
        target: str = "",
        time_range: str = "",
        start_time: str = "",
        end_time: str = "",
        context_size: int = 3,
    ) -> dict:
        return await self._request(
            "POST",
            "/qa/search",
            json_body={
                "keyword": keyword,
                "target": target,
                "time_range": time_range,
                "start_time": start_time,
                "end_time": end_time,
                "context_size": context_size,
            },
            timeout=60.0,
        )

    async def parse_media(
        self,
        *,
        message_id: str | int | None = None,
        file_path: str = "",
        url: str = "",
        kind: str = "auto",
    ) -> dict:
        return await self._request(
            "POST",
            "/media/inspect",
            json_body={
                "message_id": message_id,
                "file_path": file_path,
                "url": url,
                "kind": kind,
            },
            timeout=200.0,
        )
