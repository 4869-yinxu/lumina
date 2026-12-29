from __future__ import annotations

import json
import os
from pathlib import Path

from lumina.llm.base import ChatMessage


class UserProfileStore:
    """每用户的人物画像：从用户本人发言异步抽取的稳定事实，存在 data/profiles.json。"""

    def __init__(self, path: str, max_facts: int = 15):
        self.path = Path(path)
        self.max_facts = max_facts
        self.data: dict = {}
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                pass

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(tmp, self.path)

    def get_facts(self, user_id) -> list[str]:
        return list(self.data.get(str(user_id), {}).get("facts", []))

    def bump(self, user_id, n: int = 20) -> bool:
        """消息计数 +1，达到每 n 条返回 True（触发后台异步画像抽取）。"""
        uid = str(user_id)
        entry = self.data.setdefault(uid, {"facts": [], "count": 0})
        entry["count"] = entry.get("count", 0) + 1
        if entry["count"] % 5 == 0 or entry["count"] % n == 0:
            self._save()
        return entry["count"] % n == 0

    def set_facts(self, user_id, facts: list[str]) -> None:
        uid = str(user_id)
        entry = self.data.setdefault(uid, {"facts": [], "count": 0})
        dedup: list[str] = []
        for f in facts:
            clean = (f or "").strip()
            if clean and clean not in dedup:
                dedup.append(clean)
        entry["facts"] = dedup[: self.max_facts]
        self._save()

    def all_profiles(self) -> dict:
        return {k: v.get("facts", []) for k, v in self.data.items()}


async def extract_facts(
    provider,
    facts: list[str],
    history: str,
    *,
    target_name: str = "",
    max_facts: int = 15,
) -> list[str]:
    if not (history or "").strip():
        return facts[:max_facts]
    existing = "\n".join(facts) or "（无）"
    who_hint = f"目标用户「{target_name}」" if target_name else "该目标用户本人"
    system = (
        f"你是人物画像抽取器。仅根据下方{who_hint}自己的发言记录，提取关于该用户的稳定事实"
        "（昵称、职业/专业、偏好、兴趣、习惯等），合并重复或过时条目，"
        f"最多保留 {max_facts} 条，每行一条简短中文，绝不编造。"
    )
    user = (
        f"目标用户：{target_name or '当前用户'}\n"
        f"已有画像：\n{existing}\n\n"
        f"该用户本人的近期发言：\n{history}\n\n"
        f"请输出更新后的画像（最多 {max_facts} 条），每行一条："
    )
    try:
        resp = await provider.complete(
            [ChatMessage("system", system), ChatMessage("user", user)], []
        )
        parsed: list[str] = []
        for line in (resp.message.content or "").splitlines():
            item = line.strip().lstrip("-•*0123456789.、 ").strip()
            if item and item not in parsed:
                parsed.append(item)
        return (parsed or facts)[:max_facts]
    except Exception:  # noqa: BLE001
        return facts[:max_facts]
