from __future__ import annotations

import json

from openai import AsyncOpenAI

from lumina.llm.base import ChatMessage, ChatResponse, LLMProvider, ToolCall


class OpenAICompatProvider(LLMProvider):
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        *,
        provider_type: str = "chat",
        timeout: float = 60.0,
    ):
        self._model = model
        self.provider_type = provider_type or "chat"
        self._client = AsyncOpenAI(
            api_key=api_key or "EMPTY",
            base_url=base_url,
            timeout=timeout,
        )

    @staticmethod
    def flatten_multimodal_content(content: str | list) -> str:
        if not isinstance(content, list):
            return content or ""
        texts: list[str] = []
        img_count = 0
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text" and part.get("text"):
                texts.append(str(part["text"]))
            elif part.get("type") == "image_url":
                img_count += 1
        joined = "\n".join(texts).strip()
        if img_count and "【图片视觉识别内容】" not in joined:
            note = f"[附带 {img_count} 张图片]"
            joined = f"{joined}\n{note}".strip() if joined else note
        return joined

    def _to_openai(self, m: ChatMessage) -> dict:
        content = m.content
        if isinstance(content, list) and self.provider_type == "chat":
            content = self.flatten_multimodal_content(content)
        msg: dict = {"role": m.role, "content": content}
        if m.tool_calls:
            msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                    },
                }
                for tc in m.tool_calls
            ]
        if m.tool_call_id:
            msg["tool_call_id"] = m.tool_call_id
        return msg

    @staticmethod
    def _parse_tool_call(tc) -> ToolCall:
        raw_args = tc.function.arguments or "{}"
        try:
            parsed = json.loads(raw_args)
            if not isinstance(parsed, dict):
                return ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    arguments={},
                    raw_error=f"Invalid JSON arguments (expected JSON object, got {type(parsed).__name__}): {raw_args[:200]}",
                )
            return ToolCall(id=tc.id, name=tc.function.name, arguments=parsed)
        except json.JSONDecodeError as e:
            return ToolCall(
                id=tc.id,
                name=tc.function.name,
                arguments={},
                raw_error=f"Invalid JSON arguments: {e}. Raw: {raw_args[:200]}",
            )

    async def complete(
        self,
        messages: list[ChatMessage],
        tools: list[dict],
        max_tokens: int = 2048,
    ) -> ChatResponse:
        resp = await self._client.chat.completions.create(
            model=self._model,
            messages=[self._to_openai(m) for m in messages],
            tools=tools or None,
            max_tokens=max_tokens,
        )
        choice = resp.choices[0]
        msg = choice.message
        tool_calls = [self._parse_tool_call(tc) for tc in (msg.tool_calls or [])]
        return ChatResponse(
            message=ChatMessage(
                role="assistant",
                content=msg.content or "",
                tool_calls=tool_calls,
            ),
            finish_reason=choice.finish_reason or "",
        )
