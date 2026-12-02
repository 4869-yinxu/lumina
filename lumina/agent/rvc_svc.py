from __future__ import annotations

import asyncio
import json
import os
import shutil
import time
import uuid
from functools import partial
from pathlib import Path

import httpx

MODEL_ALIAS_SEPARATOR = "|||"

DEFAULT_CONFIG = {
    "rvc_base_url": "http://127.0.0.1:7860/",
    "svc_base_url": "http://127.0.0.1:7866/",
    "default_api": "netease",
    "nodejs_base_url": "https://163api.qijieya.cn",
    "inference_timeout": 300,
    "rvc_models_keywords": [],
    "svc_models_keywords": [],
}


def _normalize_url(url: str) -> str:
    u = (url or "").strip()
    if u and not u.endswith("/"):
        u += "/"
    return u


def _parse_models(raw_list: list[str]) -> list[dict]:
    items = []
    for raw in raw_list or []:
        parts = str(raw).split(MODEL_ALIAS_SEPARATOR, 1)
        name = parts[0]
        alias = parts[1] if len(parts) > 1 and parts[1] else ""
        display = alias or os.path.splitext(name)[0]
        items.append({"name": name, "alias": alias, "display": display, "raw": raw})
    return items


class RvcSvcManager:
    """RVC / SVC 音色翻唱管理器（适配 astrbot_plugin_rvc_svc 的 Gradio 与网易云协议）。"""

    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.config_path = self.data_dir / "rvc_svc_config.json"
        self.output_dir = self.data_dir / "rvc_outputs"
        self.tasks_path = self.data_dir / "rvc_tasks.json"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.config = self._load_config()
        self.tasks: dict[str, dict] = self._load_tasks()

    def _load_config(self) -> dict:
        cfg = dict(DEFAULT_CONFIG)
        if self.config_path.exists():
            try:
                loaded = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    cfg.update(loaded)
            except Exception:  # noqa: BLE001
                pass
        return cfg

    def _save_config(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _load_tasks(self) -> dict[str, dict]:
        if self.tasks_path.exists():
            try:
                data = json.loads(self.tasks_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:  # noqa: BLE001
                pass
        return {}

    def _save_tasks(self) -> None:
        self.tasks_path.parent.mkdir(parents=True, exist_ok=True)
        # Keep newest 50 tasks
        ordered = sorted(
            self.tasks.items(),
            key=lambda kv: kv[1].get("created_at", 0),
            reverse=True,
        )[:50]
        self.tasks = dict(ordered)
        self.tasks_path.write_text(
            json.dumps(self.tasks, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def get_config(self) -> dict:
        return {
            **self.config,
            "rvc_models": _parse_models(self.config.get("rvc_models_keywords", [])),
            "svc_models": _parse_models(self.config.get("svc_models_keywords", [])),
        }

    def update_config(self, patch: dict) -> dict:
        if "rvc_base_url" in patch and patch["rvc_base_url"] is not None:
            self.config["rvc_base_url"] = _normalize_url(str(patch["rvc_base_url"]))
        if "svc_base_url" in patch and patch["svc_base_url"] is not None:
            self.config["svc_base_url"] = _normalize_url(str(patch["svc_base_url"]))
        if patch.get("default_api") in ("netease", "netease_nodejs"):
            self.config["default_api"] = patch["default_api"]
        if "nodejs_base_url" in patch and patch["nodejs_base_url"] is not None:
            self.config["nodejs_base_url"] = str(patch["nodejs_base_url"]).rstrip("/")
        if "inference_timeout" in patch and patch["inference_timeout"] is not None:
            self.config["inference_timeout"] = max(30, int(patch["inference_timeout"]))
        if isinstance(patch.get("rvc_models_keywords"), list):
            self.config["rvc_models_keywords"] = [
                str(x).strip() for x in patch["rvc_models_keywords"] if str(x).strip()
            ]
        if isinstance(patch.get("svc_models_keywords"), list):
            self.config["svc_models_keywords"] = [
                str(x).strip() for x in patch["svc_models_keywords"] if str(x).strip()
            ]
        self._save_config()
        return self.get_config()

    def list_models(self, api_type: str = "rvc") -> list[dict]:
        key = "svc_models_keywords" if api_type == "svc" else "rvc_models_keywords"
        return _parse_models(self.config.get(key, []))

    async def check_backend(self, api_type: str = "rvc") -> dict:
        base_url = (
            self.config["svc_base_url"]
            if api_type == "svc"
            else self.config["rvc_base_url"]
        )
        t0 = time.time()
        try:
            async with httpx.AsyncClient(timeout=3.0) as hc:
                r = await hc.get(base_url)
                return {
                    "online": r.status_code < 500,
                    "status_code": r.status_code,
                    "url": base_url,
                    "latency_ms": int((time.time() - t0) * 1000),
                }
        except Exception as e:  # noqa: BLE001
            return {
                "online": False,
                "url": base_url,
                "error": str(e),
                "latency_ms": int((time.time() - t0) * 1000),
            }

    async def search_songs(self, keyword: str, limit: int = 10) -> list[dict]:
        kw = (keyword or "").strip()
        if not kw:
            return []
        api_mode = self.config.get("default_api", "netease")
        async with httpx.AsyncClient(timeout=15.0) as hc:
            if api_mode == "netease_nodejs":
                base = self.config.get("nodejs_base_url", "https://163api.qijieya.cn").rstrip("/")
                r = await hc.post(
                    f"{base}/search",
                    data={"keywords": kw, "limit": limit, "type": 1, "offset": 0},
                )
            else:
                r = await hc.post(
                    "http://music.163.com/api/search/get/web",
                    data={"s": kw, "limit": limit, "type": 1, "offset": 0},
                    headers={
                        "User-Agent": (
                            "Mozilla/5.0 (Windows NT 10.0; WOW64) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/55.0.2883.87 Safari/537.36"
                        ),
                        "Referer": "http://music.163.com",
                    },
                    cookies={"appver": "2.0.2"},
                )
            r.raise_for_status()
            payload = r.json()
        songs = ((payload or {}).get("result") or {}).get("songs") or []
        return [
            {
                "id": s["id"],
                "name": s.get("name", ""),
                "artists": "、".join(a.get("name", "") for a in (s.get("artists") or [])),
                "duration": s.get("duration", 0),
            }
            for s in songs[:limit]
        ]

    async def _predict(self, base_url: str, *args, timeout: int = 300, **kwargs):
        from gradio_client import Client

        loop = asyncio.get_running_loop()

        def _call():
            client = Client(base_url)
            job = client.submit(*args, **kwargs)
            return job.result(timeout=timeout)

        return await loop.run_in_executor(None, partial(_call))

    async def refresh_models(self, api_type: str = "rvc") -> list[dict]:
        base_url = (
            self.config["svc_base_url"]
            if api_type == "svc"
            else self.config["rvc_base_url"]
        )
        raw_models = await self._predict(base_url, api_name="/show_model", timeout=30)
        if not isinstance(raw_models, list):
            raise ValueError(f"获取模型列表失败: {raw_models}")
        key = "svc_models_keywords" if api_type == "svc" else "rvc_models_keywords"
        old_aliases = {}
        for item in self.config.get(key, []):
            parts = str(item).split(MODEL_ALIAS_SEPARATOR, 1)
            if len(parts) > 1:
                old_aliases[parts[0]] = parts[1]
        new_list = [
            f"{m}{MODEL_ALIAS_SEPARATOR}{old_aliases.get(m, '')}" for m in raw_models
        ]
        self.config[key] = new_list
        self._save_config()
        return _parse_models(new_list)

    async def _run_cover_job(self, task_id: str, params: dict) -> dict:
        api_type = params["api_type"]
        base_url = (
            self.config["svc_base_url"]
            if api_type == "svc"
            else self.config["rvc_base_url"]
        )
        timeout = int(self.config.get("inference_timeout", 300))
        try:
            result_path = await self._predict(
                base_url,
                song_name_src=str(params["song_id"]),
                key_shift=int(params.get("key_shift", 0)),
                vocal_vol=int(params.get("vocal_vol", 0)),
                inst_vol=int(params.get("inst_vol", 0)),
                model_dropdown=params["model_name"],
                api_name="/convert",
                timeout=timeout,
            )
            if not result_path or not os.path.exists(result_path):
                raise RuntimeError("推理后端未返回有效音频文件路径")

            ext = Path(result_path).suffix or ".wav"
            out_name = f"{task_id}{ext}"
            dest_path = self.output_dir / out_name
            shutil.copy2(result_path, dest_path)

            self.tasks[task_id].update(
                {
                    "status": "done",
                    "audio_file": out_name,
                    "audio_path": str(dest_path),
                    "finished_at": int(time.time()),
                }
            )
        except Exception as e:  # noqa: BLE001
            self.tasks[task_id].update(
                {
                    "status": "error",
                    "error": str(e),
                    "finished_at": int(time.time()),
                }
            )
        self._save_tasks()
        return self.tasks[task_id]

    def start_cover_task(
        self,
        song_id: str | int,
        song_name: str,
        model_name: str,
        api_type: str = "rvc",
        key_shift: int = 0,
        vocal_vol: int = 0,
        inst_vol: int = 0,
    ) -> dict:
        task_id = f"cover-{uuid.uuid4().hex[:10]}"
        params = {
            "song_id": str(song_id),
            "song_name": song_name or str(song_id),
            "model_name": model_name,
            "api_type": "svc" if api_type == "svc" else "rvc",
            "key_shift": max(-12, min(12, int(key_shift))),
            "vocal_vol": int(vocal_vol),
            "inst_vol": int(inst_vol),
        }
        task = {
            "id": task_id,
            "status": "running",
            "created_at": int(time.time()),
            "audio_file": "",
            "error": "",
            **params,
        }
        self.tasks[task_id] = task
        self._save_tasks()
        asyncio.create_task(self._run_cover_job(task_id, params))
        return task

    async def run_cover_sync(
        self,
        song_id: str | int,
        song_name: str,
        model_name: str,
        api_type: str = "rvc",
        key_shift: int = 0,
        vocal_vol: int = 0,
        inst_vol: int = 0,
    ) -> dict:
        task_id = f"cover-{uuid.uuid4().hex[:10]}"
        params = {
            "song_id": str(song_id),
            "song_name": song_name or str(song_id),
            "model_name": model_name,
            "api_type": "svc" if api_type == "svc" else "rvc",
            "key_shift": max(-12, min(12, int(key_shift))),
            "vocal_vol": int(vocal_vol),
            "inst_vol": int(inst_vol),
        }
        self.tasks[task_id] = {
            "id": task_id,
            "status": "running",
            "created_at": int(time.time()),
            "audio_file": "",
            "error": "",
            **params,
        }
        self._save_tasks()
        return await self._run_cover_job(task_id, params)

    def list_tasks(self) -> list[dict]:
        return sorted(
            self.tasks.values(),
            key=lambda t: t.get("created_at", 0),
            reverse=True,
        )

    def delete_task(self, task_id: str) -> dict:
        t = self.tasks.pop(task_id, None)
        if t and t.get("audio_file"):
            p = self.output_dir / Path(t["audio_file"]).name
            if p.is_file():
                try:
                    p.unlink()
                except OSError:
                    pass
        self._save_tasks()
        return {"deleted": True, "id": task_id}
