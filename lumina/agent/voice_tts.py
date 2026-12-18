from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

from lumina.agent.sherpa_tts import SHERPA_MODELS, SherpaTtsEngine, resolve_sherpa_model_id

DEFAULT_TTS_CONFIG = {
    "engine": "sherpa",  # sherpa | gpt-sovits
    "sherpa_model": "theresa",
    "sherpa_sid": 0,
    "sherpa_threads": 4,
    "api_url": "http://host.docker.internal:9880",
    "ref_audio_path": "/Users/a4869/project/ai-bot/gpt-sovits-gateway/references/default.wav",
    "prompt_text": "",
    "prompt_lang": "zh",
    "text_lang": "zh",
    "speed_factor": 1.0,
    "auto_voice_prob": 0,
    "max_voice_chars": 120,
}


class VoiceTtsManager:
    """Unified TTS manager: Sherpa-ONNX 18-voice offline engine + GPT-SoVITS v2 cloning/singing."""

    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.cfg_path = self.data_dir / "voice_tts_config.json"
        self.config = self._load()
        self.sherpa = SherpaTtsEngine(
            self.data_dir / "sherpa_models",
            threads=int(self.config.get("sherpa_threads") or 4),
        )

    def _load(self) -> dict:
        cfg = dict(DEFAULT_TTS_CONFIG)
        if self.cfg_path.is_file():
            try:
                loaded = json.loads(self.cfg_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    cfg.update(loaded)
            except Exception:  # noqa: BLE001
                pass
        return cfg

    def _save(self) -> None:
        self.cfg_path.parent.mkdir(parents=True, exist_ok=True)
        self.cfg_path.write_text(
            json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def get_config(self) -> dict:
        self.config = self._load()
        return {
            **self.config,
            "sherpa_models": self.sherpa.list_models(),
        }

    def update_config(self, patch: dict) -> dict:
        if patch.get("engine") in ("sherpa", "gpt-sovits"):
            self.config["engine"] = patch["engine"]
        if patch.get("sherpa_model"):
            self.config["sherpa_model"] = resolve_sherpa_model_id(str(patch["sherpa_model"]))
        if "sherpa_sid" in patch and patch["sherpa_sid"] is not None:
            self.config["sherpa_sid"] = max(0, int(patch["sherpa_sid"]))
        if "sherpa_threads" in patch and patch["sherpa_threads"] is not None:
            self.config["sherpa_threads"] = max(1, min(16, int(patch["sherpa_threads"])))
            self.sherpa.threads = self.config["sherpa_threads"]

        for k in (
            "api_url",
            "ref_audio_path",
            "prompt_text",
            "prompt_lang",
            "text_lang",
        ):
            if k in patch and patch[k] is not None:
                val = str(patch[k]).strip()
                if k == "api_url":
                    val = val.rstrip("/")
                self.config[k] = val
        if "speed_factor" in patch and patch["speed_factor"] is not None:
            self.config["speed_factor"] = max(0.5, min(2.0, float(patch["speed_factor"])))
        if "auto_voice_prob" in patch and patch["auto_voice_prob"] is not None:
            self.config["auto_voice_prob"] = max(0, min(100, int(patch["auto_voice_prob"])))
        if "max_voice_chars" in patch and patch["max_voice_chars"] is not None:
            self.config["max_voice_chars"] = max(20, min(500, int(patch["max_voice_chars"])))
        self._save()
        return self.get_config()

    async def check_health(self) -> dict:
        cfg = self._load()
        url = (cfg.get("api_url") or "").rstrip("/")
        t0 = time.time()
        gsv_online = False
        gsv_err = ""
        try:
            async with httpx.AsyncClient(timeout=4.0) as hc:
                r = await hc.get(f"{url}/")
                gsv_online = r.status_code < 500
        except Exception as e:  # noqa: BLE001
            gsv_err = str(e)

        sherpa_ready = False
        try:
            import sherpa_onnx  # noqa: F401

            sherpa_ready = True
        except Exception:  # noqa: BLE001
            sherpa_ready = False

        engine = cfg.get("engine") or "sherpa"
        return {
            "online": sherpa_ready if engine == "sherpa" else gsv_online,
            "engine": engine,
            "sherpa_ready": sherpa_ready,
            "sherpa_model": cfg.get("sherpa_model", "theresa"),
            "gpt_sovits_online": gsv_online,
            "url": url,
            "error": gsv_err,
            "latency_ms": int((time.time() - t0) * 1000),
        }

    def list_voices(self) -> list[dict]:
        return self.sherpa.list_models()

    async def synthesize(
        self,
        text: str,
        *,
        mode: str = "talk",
        speed: float | None = None,
        voice: str = "",
    ) -> bytes:
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("合成文本不能为空")

        cfg = self._load()
        spd = float(speed) if speed is not None else float(cfg.get("speed_factor") or 1.0)
        engine = (cfg.get("engine") or "sherpa").strip().lower()

        if engine == "sherpa" or (voice and resolve_sherpa_model_id(voice) in SHERPA_MODELS and voice.strip().lower() != "gpt-sovits"):
            model_id = resolve_sherpa_model_id(voice) if voice else str(cfg.get("sherpa_model") or "theresa")
            return await self.sherpa.synthesize(
                clean_text,
                model_id=model_id,
                sid=int(cfg.get("sherpa_sid") or 0),
                speed=spd,
            )

        url = (cfg.get("api_url") or "").rstrip("/")
        if not url:
            raise RuntimeError("未配置 GPT-SoVITS api_url")

        ref_path = str(cfg.get("ref_audio_path") or "").strip()
        prompt_text = str(cfg.get("prompt_text") or "").strip()

        if not ref_path:
            raise RuntimeError("请先在控制台配置参考音频路径 (ref_audio_path)")

        payload = {
            "text": clean_text,
            "text_lang": cfg.get("text_lang") or "zh",
            "ref_audio_path": ref_path,
            "prompt_text": prompt_text,
            "prompt_lang": cfg.get("prompt_lang") or "zh",
            "top_k": 5,
            "top_p": 1.0,
            "temperature": 1.0,
            "text_split_method": "cut5",
            "batch_size": 1,
            "speed_factor": max(0.5, min(2.0, spd)),
            "media_type": "wav",
            "streaming_mode": False,
        }

        async with httpx.AsyncClient(timeout=90.0) as hc:
            r = await hc.post(f"{url}/tts", json=payload)
            if r.status_code >= 400:
                try:
                    err = r.json()
                except Exception:  # noqa: BLE001
                    err = r.text
                raise RuntimeError(f"GPT-SoVITS 合成失败 ({r.status_code}): {err}")
            if len(r.content) < 512:
                raise RuntimeError("GPT-SoVITS 返回音频数据过短")
            return r.content
