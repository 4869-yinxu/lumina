from __future__ import annotations

import logging
import os
import re
import time

from lumina.llm.base import ChatMessage, ChatResponse, LLMProvider
from lumina.llm.openai_compat import OpenAICompatProvider

logger = logging.getLogger("lumina")

_ENV_RE = re.compile(r"^\$\{([A-Za-z0-9_]+)\}$")


def _resolve(value):
    if isinstance(value, str):
        m = _ENV_RE.match(value.strip())
        if m:
            return os.environ.get(m.group(1), "")
    return value


def load_providers_config(path: str) -> dict | None:
    if not path or not os.path.exists(path):
        return None
    import yaml

    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def get_embedding_config(cfg: dict | None) -> tuple[str, str, str] | None:
    """从配置里找 type=embedding 的供应商，返回 (base_url, model, api_key)。"""
    for p in (cfg or {}).get("providers", []) or []:
        if p.get("type") == "embedding":
            return (
                str(_resolve(p.get("base_url", "")) or ""),
                str(_resolve(p.get("model", "")) or ""),
                str(_resolve(p.get("api_key", "")) or ""),
            )
    return None


def _has_image_parts(messages: list[ChatMessage]) -> bool:
    for m in messages:
        if isinstance(m.content, list):
            for part in m.content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    return True
    return False


def _build_ocr_messages(messages: list[ChatMessage]) -> list[ChatMessage]:
    for m in reversed(messages):
        if isinstance(m.content, list):
            img_parts = [
                p for p in m.content if isinstance(p, dict) and p.get("type") == "image_url"
            ]
            if img_parts:
                return [
                    ChatMessage(
                        role="user",
                        content=[
                            {
                                "type": "text",
                                "text": "请准确识别并完整提取图片中的所有文字、报错提示、按钮状态与关键信息，直接输出识别结果。",
                            },
                            *img_parts,
                        ],
                    )
                ]
    return messages


def _inject_vision_caption(messages: list[ChatMessage], caption: str) -> None:
    for idx in range(len(messages) - 1, -1, -1):
        m = messages[idx]
        if isinstance(m.content, list):
            texts = [
                str(p.get("text", ""))
                for p in m.content
                if isinstance(p, dict) and p.get("type") == "text" and p.get("text")
            ]
            base = "\n".join(texts).strip()
            enriched = (
                f"{base}\n【图片视觉识别内容】\n{caption}".strip()
                if base
                else f"【图片视觉识别内容】\n{caption}"
            )
            messages[idx] = ChatMessage(
                role=m.role,
                content=enriched,
                tool_calls=m.tool_calls,
                tool_call_id=m.tool_call_id,
            )
            break


class ProviderManager(LLMProvider):
    def __init__(
        self,
        providers: dict[str, LLMProvider],
        default: str,
        fallback: list[str],
        *,
        cooldown_seconds: float = 60.0,
    ):
        self.providers = providers
        self.default = default
        self.fallback = fallback or []
        self.cooldown_seconds = cooldown_seconds
        self._cooldown_until: dict[str, float] = {}

    def clear_cooldowns(self) -> None:
        self._cooldown_until.clear()

    def _candidate_order(
        self,
        preferred: str | None = None,
        fallback_override: list[str] | None = None,
        require_vision: bool = False,
    ) -> list[str]:
        raw: list[str] = []
        if preferred and preferred in self.providers:
            raw.append(preferred)
        chain = fallback_override if fallback_override is not None else [self.default, *self.fallback]
        for pid in chain:
            if pid and pid in self.providers and pid not in raw:
                raw.append(pid)

        if require_vision:
            vision_first = [
                pid
                for pid in raw
                if getattr(self.providers[pid], "provider_type", "chat") in ("vision", "multimodal")
            ]
            # 仅在未指定显式 fallback_override 时，才允许回退到全局配置的 vision/multimodal 节点
            if not vision_first and fallback_override is None:
                for pid, prov in self.providers.items():
                    if getattr(prov, "provider_type", "chat") in ("vision", "multimodal"):
                        vision_first.append(pid)
            others = [pid for pid in raw if pid not in vision_first]
            raw = vision_first + others
        else:
            non_vision_only = [
                pid
                for pid in raw
                if getattr(self.providers[pid], "provider_type", "chat") != "vision"
            ]
            if non_vision_only:
                raw = non_vision_only
        return raw

    async def complete(
        self,
        messages: list[ChatMessage],
        tools: list[dict],
        max_tokens: int = 2048,
        *,
        preferred: str | None = None,
        fallback_override: list[str] | None = None,
        require_vision: bool = False,
    ) -> ChatResponse:
        candidates = self._candidate_order(
            preferred=preferred,
            fallback_override=fallback_override,
            require_vision=require_vision,
        )
        if not candidates:
            raise RuntimeError("no LLM provider available")

        now = time.monotonic()
        active = [pid for pid in candidates if self._cooldown_until.get(pid, 0.0) <= now]
        if not active:
            # 全部候选都在冷却期内时，挑选冷却最早结束的一个兜底尝试
            earliest = min(candidates, key=lambda pid: self._cooldown_until.get(pid, 0.0))
            active = [earliest]

        work_messages = list(messages)
        last_err: Exception | None = None
        for idx, pid in enumerate(active):
            prov = self.providers[pid]
            ptype = getattr(prov, "provider_type", "chat")
            has_chat_after = any(
                getattr(self.providers[nxt], "provider_type", "chat") in ("chat", "multimodal")
                for nxt in active[idx + 1 :]
            )
            try:
                if ptype == "vision" and _has_image_parts(work_messages) and (tools or has_chat_after):
                    ocr_resp = await prov.complete(_build_ocr_messages(work_messages), [], min(max_tokens, 1024))
                    self._cooldown_until.pop(pid, None)
                    caption = (ocr_resp.message.content or "").strip()
                    if caption:
                        _inject_vision_caption(work_messages, caption)
                    if has_chat_after:
                        continue
                    return ocr_resp

                resp = await prov.complete(work_messages, tools, max_tokens)
                self._cooldown_until.pop(pid, None)
                return resp
            except Exception as e:  # noqa: BLE001
                last_err = e
                status_code = getattr(e, "status_code", None)
                if self.cooldown_seconds > 0 and status_code != 400:
                    self._cooldown_until[pid] = time.monotonic() + self.cooldown_seconds
                    logger.warning("provider '%s' failed (cooldown %.0fs): %s", pid, self.cooldown_seconds, e)
                else:
                    logger.warning("provider '%s' failed (no cooldown, status=%s): %s", pid, status_code, e)
        if last_err is not None:
            raise last_err
        raise RuntimeError("no LLM provider available")

    @classmethod
    def from_config(
        cls,
        cfg: dict | None,
        env_defaults: dict | None = None,
        *,
        cooldown_seconds: float = 60.0,
    ) -> "ProviderManager":
        env_defaults = env_defaults or {}
        providers: dict[str, LLMProvider] = {}
        for p in (cfg or {}).get("providers", []) or []:
            pid = p.get("id")
            if not pid:
                continue
            ptype = p.get("type") or "chat"
            if ptype not in ("chat", "vision", "multimodal"):
                continue
            providers[pid] = OpenAICompatProvider(
                api_key=str(_resolve(p.get("api_key", "")) or ""),
                base_url=str(_resolve(p.get("base_url", "")) or ""),
                model=str(_resolve(p.get("model", "")) or ""),
                provider_type=ptype,
            )
        if not providers:
            providers["deepseek"] = OpenAICompatProvider(
                api_key=env_defaults.get("api_key", ""),
                base_url=env_defaults.get("base_url", "https://api.deepseek.com"),
                model=env_defaults.get("model", "deepseek-flash"),
            )
        default = (cfg or {}).get("default_provider") or next(iter(providers))
        fallback = (cfg or {}).get("fallback") or []
        return cls(providers, default, fallback, cooldown_seconds=cooldown_seconds)
