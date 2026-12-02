from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path


class StatsStore:
    """每日统计（处理消息数、发说说数等），用于自动说说的「真实数据」。"""

    def __init__(self, path: str):
        self.path = Path(path)
        self.data: dict = {}
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def _today() -> str:
        return datetime.now().strftime("%Y-%m-%d")

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def bump(self, key: str) -> None:
        entry = self.data.setdefault(self._today(), {"messages": 0, "posts": 0})
        entry[key] = entry.get(key, 0) + 1
        self._save()

    def today(self) -> dict:
        return self.data.get(self._today(), {"messages": 0, "posts": 0})
