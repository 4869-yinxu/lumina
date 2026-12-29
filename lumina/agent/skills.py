from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import yaml

from lumina.tools.registry import Tool


def _parse_skill_md(md_path: Path) -> tuple[dict, str]:
    text = md_path.read_text(encoding="utf-8")
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            fm_raw = text[4:end]
            body = text[end + 5 :].strip()
            try:
                meta = yaml.safe_load(fm_raw) or {}
                if isinstance(meta, dict):
                    return meta, body
            except Exception:  # noqa: BLE001
                pass
    return {}, text.strip()


class SkillStore:
    """支持标准 `SKILL.md` 三级渐进披露（Level 1 目录 -> Level 2 正文 -> Level 3 references/）与轻量 JSON 触发技能。"""

    def __init__(self, path: str, skill_dirs: list[str] | None = None):
        self.path = Path(path)
        self.skill_dirs = [Path(d) for d in (skill_dirs or [])]
        self.data: dict = {"skills": {}}
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                pass
        self.data.setdefault("skills", {})
        self._md_skills: dict[str, dict] = {}
        self.reload_dirs()

    def reload_dirs(self) -> int:
        discovered: dict[str, dict] = {}
        for root in self.skill_dirs:
            if not root.exists() or not root.is_dir():
                continue
            for child in sorted(root.iterdir()):
                if not child.is_dir():
                    continue
                md_file = child / "SKILL.md"
                if not md_file.is_file():
                    continue
                meta, body = _parse_skill_md(md_file)
                name = str(meta.get("name") or child.name).strip()
                desc = str(
                    meta.get("description_zh")
                    or meta.get("description")
                    or meta.get("display_name")
                    or name
                ).strip()
                raw_groups = meta.get("groups")
                groups = (
                    [str(g).strip() for g in raw_groups if str(g).strip()]
                    if isinstance(raw_groups, list)
                    else []
                )
                raw_triggers = meta.get("triggers") or meta.get("trigger") or []
                if isinstance(raw_triggers, str):
                    triggers = [t.strip() for t in raw_triggers.split(",") if t.strip()]
                elif isinstance(raw_triggers, list):
                    triggers = [str(t).strip() for t in raw_triggers if str(t).strip()]
                else:
                    triggers = []
                refs = []
                for sub in sorted(child.rglob("*")):
                    if sub.is_file() and sub.name != "SKILL.md":
                        refs.append(sub.relative_to(child).as_posix())
                discovered[name] = {
                    "id": f"md:{name}",
                    "kind": "skill_md",
                    "name": name,
                    "display_name": str(meta.get("display_name") or name),
                    "description": desc,
                    "trigger": triggers,
                    "groups": groups,
                    "dir": child,
                    "body": body,
                    "references": refs,
                }
        self._md_skills = discovered
        return len(discovered)

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(tmp, self.path)

    @staticmethod
    def _allowed_in_group(
        skill_name: str,
        skill_groups: list[str],
        group_id: int | str | None,
        enabled_skills: list[str] | None,
    ) -> bool:
        gid = str(group_id or "")
        # 若技能自身声明了专属群列表，非目标群一律不可见
        if skill_groups and gid not in skill_groups:
            return False
        # 若群工作区显式指定了 enabled_skills 白名单，按白名单过滤 SKILL.md
        if enabled_skills is not None and skill_name not in enabled_skills:
            return False
        return True

    def list_skills(self) -> list[dict]:
        out = [
            {
                "id": k,
                "kind": "json",
                "name": v.get("name", ""),
                "description": (v.get("prompt") or "")[:120],
                "trigger": v.get("trigger", []),
                "prompt": v.get("prompt", ""),
                "groups": v.get("groups", []),
            }
            for k, v in self.data["skills"].items()
        ]
        for s in self._md_skills.values():
            out.append(
                {
                    "id": s["id"],
                    "kind": "skill_md",
                    "name": s["name"],
                    "display_name": s["display_name"],
                    "description": s["description"],
                    "trigger": s["trigger"],
                    "groups": s["groups"],
                    "references": s["references"],
                }
            )
        return out

    def catalog_for_group(
        self,
        group_id: int | str | None,
        enabled_skills: list[str] | None = None,
    ) -> list[dict]:
        """返回当前会话可见的 Level-1 `SKILL.md` 元数据目录（不注入全文，节省上下文 Token）。"""
        out = []
        for s in self._md_skills.values():
            if not self._allowed_in_group(
                s["name"], s["groups"], group_id, enabled_skills
            ):
                continue
            out.append(
                {
                    "name": s["name"],
                    "display_name": s["display_name"],
                    "description": s["description"],
                    "references": s["references"],
                }
            )
        return out

    def pinned_prompts_for_group(
        self,
        group_id: int | str | None,
        enabled_skills: list[str] | None = None,
        *,
        max_inline_ref_chars: int = 3500,
    ) -> list[str]:
        """当群工作区显式绑定了少量核心专属技能（1..3 个）时，直接预载其 SKILL.md 与紧凑参考细则，消除多轮 read_skill 延迟与漏调。"""
        if not isinstance(enabled_skills, list) or not (1 <= len(enabled_skills) <= 3):
            return []
        prompts: list[str] = []
        for sname in enabled_skills:
            s = self._md_skills.get(sname)
            if not s or not self._allowed_in_group(
                s["name"], s["groups"], group_id, enabled_skills
            ):
                continue
            block = f"【本群专属作业规范：{s['display_name']} ({s['name']})】\n{s['body']}"
            skill_root = Path(s["dir"]).resolve()
            for ref in s.get("references") or []:
                ref_path = (skill_root / ref).resolve()
                if not ref_path.is_relative_to(skill_root) or not ref_path.is_file():
                    continue
                try:
                    ref_txt = ref_path.read_text(encoding="utf-8").strip()
                except Exception:  # noqa: BLE001
                    continue
                if 0 < len(ref_txt) <= max_inline_ref_chars:
                    block += f"\n\n[附属参考 {ref}]\n{ref_txt}"
            prompts.append(block)
        return prompts

    def read_skill_content(
        self,
        name: str,
        reference: str = "",
        *,
        group_id: int | str | None = None,
        enabled_skills: list[str] | None = None,
    ) -> dict:
        target = self._md_skills.get(name)
        if target is None:
            # 兼容按 display_name 或 JSON 技能名查找
            for s in self._md_skills.values():
                if s["display_name"] == name or s["id"] == name:
                    target = s
                    break
        if target is None:
            for k, v in self.data["skills"].items():
                if k == name or v.get("name") == name:
                    if not self._allowed_in_group(
                        v.get("name", ""),
                        v.get("groups") or [],
                        group_id,
                        enabled_skills,
                    ):
                        return {"error": f"当前会话无权访问技能 {name}"}
                    return {
                        "name": v.get("name", name),
                        "kind": "json",
                        "content": v.get("prompt", ""),
                        "references": [],
                    }
            return {"error": f"技能不存在：{name}"}

        if not self._allowed_in_group(
            target["name"], target["groups"], group_id, enabled_skills
        ):
            return {"error": f"当前群无权访问技能：{target['name']}"}

        ref = (reference or "").strip().lstrip("@")
        if not ref:
            return {
                "name": target["name"],
                "display_name": target["display_name"],
                "kind": "skill_md",
                "content": target["body"],
                "references": target["references"],
            }

        skill_root = Path(target["dir"]).resolve()
        ref_path = (skill_root / ref).resolve()
        if not ref_path.is_relative_to(skill_root) or not ref_path.is_file():
            return {"error": f"技能附属文件不存在或路径非法：{reference}"}
        return {
            "name": target["name"],
            "reference": ref_path.relative_to(skill_root).as_posix(),
            "content": ref_path.read_text(encoding="utf-8"),
        }

    def create(
        self,
        name: str,
        trigger: str,
        prompt: str,
        groups: list[str] | None = None,
    ) -> dict:
        sid = f"s-{uuid.uuid4().hex[:8]}"
        triggers = [t.strip() for t in (trigger or "").split(",") if t.strip()]
        entry: dict = {
            "name": name,
            "trigger": triggers,
            "prompt": prompt,
        }
        if groups:
            entry["groups"] = [str(g).strip() for g in groups if str(g).strip()]
        self.data["skills"][sid] = entry
        self._save()
        return {"created": True, "id": sid, "name": name}

    def delete(self, sid: str) -> dict:
        if sid in self.data["skills"]:
            del self.data["skills"][sid]
            self._save()
        return {"deleted": True, "id": sid}

    def update(
        self, sid: str, name=None, trigger=None, prompt=None, groups=None
    ) -> dict:
        s = self.data["skills"].get(sid)
        if s is None:
            return {"error": "技能不存在（SKILL.md 文件技能请直接编辑对应文件并重载）"}
        if name is not None:
            s["name"] = name
        if trigger is not None:
            if isinstance(trigger, list):
                s["trigger"] = [str(t).strip() for t in trigger if str(t).strip()]
            else:
                s["trigger"] = [t.strip() for t in str(trigger).split(",") if t.strip()]
        if prompt is not None:
            s["prompt"] = prompt
        if groups is not None:
            s["groups"] = [str(g).strip() for g in groups if str(g).strip()]
        self._save()
        return {"updated": True, "id": sid}

    def match(
        self,
        message: str,
        *,
        group_id: int | str | None = None,
        enabled_skills: list[str] | None = None,
        style_mode: str = "casual",
    ) -> list[dict]:
        """按触发词匹配轻量 JSON 技能（受群作用域与工作区模式约束）。"""
        out = []
        msg = (message or "").lower()
        for v in self.data["skills"].values():
            sname = v.get("name", "")
            sgroups = v.get("groups") or []
            if style_mode == "assistant" and not sgroups:
                if enabled_skills is None or sname not in enabled_skills:
                    continue
            if not self._allowed_in_group(
                sname,
                sgroups,
                group_id,
                enabled_skills,
            ):
                continue
            for t in v.get("trigger", []):
                if t and t.lower() in msg:
                    out.append(v)
                    break
        return out


def read_skill_tool(store: SkillStore) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        ctx = context or {}
        return store.read_skill_content(
            name=str(arguments.get("name") or "").strip(),
            reference=str(arguments.get("reference") or "").strip(),
            group_id=ctx.get("group_id") or ctx.get("workspace_group_id"),
            enabled_skills=ctx.get("workspace_skills"),
        )

    return Tool(
        name="read_skill",
        description=(
            "按需读取已激活技能（SKILL.md）的详细操作手册正文或附属参考文件（如 references/*.md）。"
            "当上下文【可用技能目录】中有匹配当前问题的技能时，先调用本工具读取其完整操作规范再执行。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "技能名称（如 taojin-manual-lookup）"},
                "reference": {
                    "type": "string",
                    "description": "可选：技能目录内的附属相对路径（如 references/feishu-read.md），留空则读取 SKILL.md 主正文",
                },
            },
            "required": ["name"],
        },
        risk="safe",
        category="技能",
        run_func=run,
    )


def list_skills_tool(store: SkillStore) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        ctx = context or {}
        gid = ctx.get("group_id")
        ws_skills = ctx.get("workspace_skills")
        visible = [
            s
            for s in store.list_skills()
            if store._allowed_in_group(
                s["name"],
                s.get("groups") or [],
                gid,
                ws_skills if s.get("kind") == "skill_md" else None,
            )
        ]
        return {"skills": visible}

    return Tool(
        name="list_skills",
        description="列出当前会话可用的所有技能。",
        parameters={"type": "object", "properties": {}, "required": []},
        risk="safe",
        category="技能",
        run_func=run,
    )


def create_skill_tool(store: SkillStore) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        return store.create(
            arguments.get("name", ""),
            arguments.get("trigger", ""),
            arguments.get("prompt", ""),
        )

    return Tool(
        name="create_skill",
        description=(
            "创建一个轻量触发词技能：name 是技能名；trigger 是触发词（逗号分隔，命中自动注入）；"
            "prompt 是技能指令/步骤。例如「查天气」技能：trigger='天气'，prompt='用 get_weather 查当地天气并给出穿衣建议'。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "技能名"},
                "trigger": {"type": "string", "description": "触发词，逗号分隔"},
                "prompt": {"type": "string", "description": "技能指令/步骤"},
            },
            "required": ["name", "prompt"],
        },
        risk="admin",
        category="技能",
        run_func=run,
    )


def delete_skill_tool(store: SkillStore) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        return store.delete(arguments.get("id", ""))

    return Tool(
        name="delete_skill",
        description="删除一个轻量 JSON 技能。",
        parameters={
            "type": "object",
            "properties": {"id": {"type": "string", "description": "技能 id"}},
            "required": ["id"],
        },
        risk="admin",
        category="技能",
        run_func=run,
    )
