from __future__ import annotations

import array
import asyncio
import io
import threading
import wave
from pathlib import Path
from typing import Any

import httpx

SHERPA_MODELS: dict[str, dict[str, Any]] = {
    "theresa": {
        "label": "德丽莎（崩坏 · 萝莉音，22.05kHz）",
        "file": "theresa.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-theresa/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "bronya": {
        "label": "布洛妮娅（崩坏 · 清冷少女，22.05kHz）",
        "file": "bronya.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-bronya/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "keqing": {
        "label": "刻晴（原神，22.05kHz）",
        "file": "keqing.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-keqing/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "eula": {
        "label": "优菈（原神，22.05kHz）",
        "file": "eula.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-eula/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "melo-zh": {
        "label": "MeloTTS（自然成年女声，44.1kHz）",
        "file": "model.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-melo-tts-zh_en/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "fanchen-c": {
        "label": "fanchen-C（187 个说话人，16kHz）",
        "file": "vits-zh-hf-fanchen-C.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-fanchen-C/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "fanchen-wnj": {
        "label": "fanchen-wnj（多说话人，16kHz）",
        "file": "vits-zh-hf-fanchen-wnj.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-fanchen-wnj/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "fanchen-unity": {
        "label": "fanchen-unity（多说话人，16kHz）",
        "file": "vits-zh-hf-fanchen-unity.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-fanchen-unity/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "aishell3": {
        "label": "AISHELL-3（174 个说话人，22.05kHz）",
        "file": "vits-aishell3.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-aishell3/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "doom": {
        "label": "Doom（Dota2，22.05kHz）",
        "file": "doom.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-doom/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "echo": {
        "label": "Echo（Overwatch，22.05kHz）",
        "file": "echo.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-echo/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "zenyatta": {
        "label": "禅雅塔（Overwatch，22.05kHz）",
        "file": "zenyatta.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-zenyatta/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "abyssinvoker": {
        "label": "深渊祈求者（Dota2，22.05kHz）",
        "file": "abyssinvoker.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-abyssinvoker/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "zhi": {
        "label": "智慧老者（多说话人，16kHz）",
        "file": "vits-zh-hf-fanchen-ZhiHuiLaoZhe.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-fanchen-ZhiHuiLaoZhe/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "zhi-new": {
        "label": "智慧老者·新版（多说话人，16kHz）",
        "file": "vits-zh-hf-fanchen-ZhiHuiLaoZhe_new.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-zh-hf-fanchen-ZhiHuiLaoZhe_new/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "cantonese": {
        "label": "粤语 · 小麦（22.05kHz）",
        "file": "vits-cantonese-hf-xiaomaiiwn.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-cantonese-hf-xiaomaiiwn/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "zh-jp": {
        "label": "中日双语 · zomehwh（22.05kHz）",
        "file": "vits-hf-zh-jp-zomehwh.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-hf-zh-jp-zomehwh/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
    "huayan": {
        "label": "华言 · Piper 轻量版（22.05kHz）",
        "file": "zh_CN-huayan-x_low.onnx",
        "base": "https://hf-mirror.com/csukuangfj/vits-piper-zh_CN-huayan-x_low/resolve/main/",
        "extra": ["lexicon.txt", "tokens.txt"],
    },
}


def resolve_sherpa_model_id(name: str) -> str:
    q = (name or "").strip().lower()
    if not q or q in SHERPA_MODELS:
        return q or "theresa"
    for mid, spec in SHERPA_MODELS.items():
        if q in mid.lower() or q in spec["label"].lower():
            return mid
    return "theresa"


def to_wav_bytes(samples: list[float] | Any, sample_rate: int) -> bytes:
    """Encode float32 [-1.0, 1.0] mono PCM samples into standard 16-bit WAV bytes."""
    pcm = array.array("h", (max(-32767, min(32767, int(round(float(s) * 32767.0)))) for s in samples))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


class SherpaTtsEngine:
    """Lightweight offline VITS ONNX TTS engine (ported from dsh-pet-voice)."""

    def __init__(self, models_root: Path, threads: int = 4):
        self.models_root = Path(models_root)
        self.threads = max(1, int(threads))
        self._lock = threading.Lock()
        self._dl_lock = asyncio.Lock()
        self._tts_cache: dict[str, Any] = {}

    def is_downloaded(self, model_id: str) -> bool:
        spec = SHERPA_MODELS.get(model_id)
        if not spec:
            return False
        d = self.models_root / model_id
        return (d / spec["file"]).is_file() and all((d / f).is_file() for f in spec["extra"])

    def list_models(self) -> list[dict[str, Any]]:
        return [
            {
                "id": mid,
                "label": spec["label"],
                "downloaded": self.is_downloaded(mid),
            }
            for mid, spec in SHERPA_MODELS.items()
        ]

    async def ensure_model(self, model_id: str) -> Path:
        mid = model_id if model_id in SHERPA_MODELS else "theresa"
        spec = SHERPA_MODELS[mid]
        model_dir = self.models_root / mid
        if self.is_downloaded(mid):
            return model_dir

        async with self._dl_lock:
            if self.is_downloaded(mid):
                return model_dir
            model_dir.mkdir(parents=True, exist_ok=True)
            needed = [spec["file"], *spec["extra"]]
            async with httpx.AsyncClient(timeout=180.0, follow_redirects=True) as hc:
                for fname in needed:
                    dst = model_dir / fname
                    if dst.is_file() and dst.stat().st_size > 0:
                        continue
                    part = model_dir / f"{fname}.part"
                    url = f"{spec['base']}{fname}"
                    async with hc.stream("GET", url) as resp:
                        resp.raise_for_status()
                        with open(part, "wb") as fh:
                            async for chunk in resp.aiter_bytes(chunk_size=65536):
                                fh.write(chunk)
                    part.replace(dst)
        return model_dir

    def _get_tts(self, model_id: str, model_dir: Path):
        if model_id in self._tts_cache:
            return self._tts_cache[model_id]

        import sherpa_onnx

        spec = SHERPA_MODELS[model_id]
        cfg = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                    model=str(model_dir / spec["file"]),
                    lexicon=str(model_dir / "lexicon.txt"),
                    tokens=str(model_dir / "tokens.txt"),
                ),
                num_threads=self.threads,
                provider="cpu",
                debug=False,
            ),
            max_num_sentences=1,
        )
        tts = sherpa_onnx.OfflineTts(cfg)
        self._tts_cache[model_id] = tts
        return tts

    async def synthesize(
        self,
        text: str,
        *,
        model_id: str = "theresa",
        sid: int = 0,
        speed: float = 1.0,
    ) -> bytes:
        mid = resolve_sherpa_model_id(model_id)
        model_dir = await self.ensure_model(mid)
        spd = max(0.5, min(2.0, float(speed)))
        loop = asyncio.get_running_loop()

        def _run() -> bytes:
            with self._lock:
                tts = self._get_tts(mid, model_dir)
                audio = tts.generate(text, sid=int(sid), speed=spd)
                return to_wav_bytes(audio.samples, audio.sample_rate)

        return await loop.run_in_executor(None, _run)
