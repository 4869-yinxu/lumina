from __future__ import annotations

import re
from dataclasses import dataclass

_CQ_REPLY_RE = re.compile(r"\[CQ:reply,id=(-?\d+)[^\]]*\]")
_CQ_AT_RE = re.compile(r"\[CQ:at,qq=([^,\]]+)(?:,name=([^\]]+))?[^\]]*\]")
_CQ_IMAGE_RE = re.compile(r"\[CQ:image,[^\]]*\]")
_CQ_RECORD_RE = re.compile(r"\[CQ:record,[^\]]*\]")
_CQ_FILE_RE = re.compile(r"\[CQ:file,[^\]]*\]")
_CQ_ANY_RE = re.compile(r"\[CQ:([a-zA-Z0-9_]+),[^\]]*\]")


@dataclass
class MessageEvent:
    message_type: str  # "group" | "private"
    user_id: int
    group_id: int | None
    message: list[dict]
    raw_message: str
    message_id: int
    sender_nickname: str = ""


def parse_event(payload: dict) -> MessageEvent | None:
    if payload.get("post_type") != "message":
        return None
    if payload.get("message_type") not in ("group", "private"):
        return None
    sender = payload.get("sender") or {}
    nickname = sender.get("card") or sender.get("nickname") or ""
    return MessageEvent(
        message_type=payload["message_type"],
        user_id=int(payload["user_id"]),
        group_id=int(payload["group_id"]) if payload.get("group_id") else None,
        message=payload.get("message", []),
        raw_message=payload.get("raw_message", ""),
        message_id=int(payload["message_id"]),
        sender_nickname=nickname,
    )


def is_mentioned(event: MessageEvent, bot_id: int) -> bool:
    for seg in event.message:
        if seg.get("type") == "at" and str(seg.get("data", {}).get("qq", "")) == str(bot_id):
            return True
    return f"[CQ:at,qq={bot_id}" in (event.raw_message or "")


def normalize_cq_text(event: MessageEvent) -> tuple[str, int | None]:
    """将 OneBot 消息段或原始 CQ 码归一化为无 `[CQ:...]` 的干净语义文本与被引用 message_id。"""
    reply_id: int | None = None
    parts: list[str] = []

    if event.message:
        for seg in event.message:
            stype = seg.get("type")
            data = seg.get("data") or {}
            if stype == "reply":
                raw_id = data.get("id")
                if raw_id is not None and reply_id is None:
                    try:
                        reply_id = int(raw_id)
                    except (TypeError, ValueError):
                        pass
            elif stype == "text":
                t = str(data.get("text") or "")
                if t:
                    parts.append(t)
            elif stype == "at":
                who = data.get("name") or data.get("qq") or ""
                if who:
                    parts.append(f"@{who}")
            elif stype == "image":
                parts.append(str(data.get("summary") or "[图片]"))
            elif stype == "file":
                fname = data.get("name") or data.get("file") or "文件"
                parts.append(f"[文件:{fname}]")
            elif stype == "record":
                parts.append("[语音]")

    raw = event.raw_message or ""
    if reply_id is None:
        m = _CQ_REPLY_RE.search(raw)
        if m:
            try:
                reply_id = int(m.group(1))
            except ValueError:
                pass

    text = "".join(parts).strip() if parts else raw
    # 兜底剥离残余原始 CQ 码，避免写入记忆后诱导模型模仿
    text = _CQ_REPLY_RE.sub("", text)
    text = _CQ_AT_RE.sub(lambda m: f"@{m.group(2) or m.group(1)}", text)
    text = _CQ_IMAGE_RE.sub("[图片]", text)
    text = _CQ_RECORD_RE.sub("[语音]", text)
    text = _CQ_FILE_RE.sub("[文件]", text)
    text = _CQ_ANY_RE.sub(lambda m: f"[{m.group(1)}]", text)
    return text.strip() or "[图片]", reply_id


_OUTBOUND_AT_RE = re.compile(r"(?<![A-Za-z0-9._%+-])@(\d{5,12})(?![A-Za-z0-9.])")


def format_outbound_group_message(text: str) -> str | list[dict]:
    """将群回复中的 `@123456789` 转为真实 OneBot `at` 消息段（跳过邮箱地址），避免裸露冷冰冰的纯数字。"""
    if not text or "@" not in text:
        return text
    matches = list(_OUTBOUND_AT_RE.finditer(text))
    if not matches:
        return text
    segments: list[dict] = []
    pos = 0
    for m in matches:
        if m.start() > pos:
            segments.append({"type": "text", "data": {"text": text[pos : m.start()]}})
        segments.append({"type": "at", "data": {"qq": m.group(1)}})
        pos = m.end()
    if pos < len(text):
        segments.append({"type": "text", "data": {"text": text[pos:]}})
    return segments
