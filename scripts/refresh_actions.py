#!/usr/bin/env python3
"""从 SnowLuma 源码自动重生成 snowluma_actions.json（保留人工维护的 risk/分类）。

用途：SnowLuma 升级后，action schema 会变（如 commentlist→comments、tid→comment_id）。
不用再手改 JSON，跑一次本脚本即可：

    python3 scripts/refresh_actions.py --snowluma-dir ../SnowLuma

逻辑：
  1. 解析 packages/onebot/src/actions/*.ts 里的 defineAction 块，提取 name/summary/
     params/readOnly。
  2. 与现有 snowluma_actions.json 合并：
     - 已有动作：保留人工的 risk 和 category，仅刷新 schema（summary/params）。
     - 新动作：readOnly=true → safe，否则 risky；category 用文件→分类映射兜底。
     - 已删除动作：从 JSON 里去掉。
  3. 写回 lumina/tools/snowluma_actions.json。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ACTIONS_OUT = Path(__file__).resolve().parent.parent / "lumina" / "tools" / "snowluma_actions.json"

# 源文件 → 中文分类（新动作兜底；已有动作沿用现有分类）
FILE_CATEGORY = {
    "qzone": "空间",
    "qzone-public": "空间",
    "message": "消息",
    "group-admin": "群管理",
    "group-info": "群信息",
    "group-file": "群文件",
    "group-album": "群相册",
    "friend": "好友",
    "info": "信息",
    "system-face": "系统表情",
    "stream-file": "流式接口",
    "stream-download": "流式接口",
    "request": "请求",
    "extended": "扩展",
}

TYPE_MAP = {
    "string": "string",
    "int": "integer",
    "uint": "integer",
    "userId": "integer",
    "bool": "boolean",
    "array": "array",
    "number": "number",
}

NAME_RE = re.compile(r"name:\s*['\"]([a-z_0-9]+)['\"]")
SUMMARY_RE = re.compile(r"summary:\s*['\"]([^'\"]*)['\"]")
READONLY_RE = re.compile(r"readOnly:\s*(true|false)")
PARAM_RE = re.compile(
    r"(\w+):\s*f\.(\w+)(?:\([^)]*\))?\s*\.describe\(\s*['\"]([^'\"]*)['\"]\s*\)"
    r"(?:\s*\.optional\(\))?(?:\s*\.default\([^)]*\))?"
)


def _match_braces(text: str, start: int) -> int:
    """从 start 处（'defineAction({' 的 '{' 位置）找到匹配的 '}'。

    注：这是「够用就好」的括号计数，不处理字符串里的 {}。所以本脚本定位是
    「辅助刷新」，不是可信的自动源——新增/刷新结果仍需人工复核后再提交。
    """
    depth = 0
    i = start
    while i < len(text):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _extract_params(block: str) -> list[dict]:
    m = re.search(r"params:\s*\{", block)
    if not m:
        return []
    body = block[m.end():]
    # 找到 params 块的匹配 '}'（忽略嵌套）
    depth = 1
    i = 0
    while i < len(body) and depth > 0:
        if body[i] == "{":
            depth += 1
        elif body[i] == "}":
            depth -= 1
        i += 1
    params_body = body[:i]
    out = []
    for pm in PARAM_RE.finditer(params_body):
        name, ftype, desc = pm.group(1), pm.group(2), pm.group(3)
        required = ".optional()" not in pm.group(0) and ".default(" not in pm.group(0)
        out.append({
            "name": name,
            "type": TYPE_MAP.get(ftype, "string"),
            "description": desc,
            "required": required,
        })
    return out


def parse_source(snowluma_dir: Path) -> list[dict]:
    actions_dir = snowluma_dir / "packages" / "onebot" / "src" / "actions"
    out = []
    for f in sorted(actions_dir.glob("*.ts")):
        text = f.read_text(encoding="utf-8")
        category = FILE_CATEGORY.get(f.stem, "其他")
        pos = 0
        while True:
            m = re.search(r"defineAction\(\{", text[pos:])
            if not m:
                break
            brace_start = pos + m.end() - 1  # '{' 位置
            brace_end = _match_braces(text, brace_start)
            if brace_end < 0:
                break
            block = text[pos + m.start():brace_end + 1]
            nm = NAME_RE.search(block)
            if nm:
                out.append({
                    "name": nm.group(1),
                    "category": category,
                    "description": (SUMMARY_RE.search(block) or [None, ""])[1],
                    "readOnly": (READONLY_RE.search(block) or [None, "false"])[1] == "true",
                    "params": _extract_params(block),
                })
            pos = brace_end + 1
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snowluma-dir", default=str(Path(__file__).resolve().parent.parent.parent / "SnowLuma"))
    ap.add_argument("--out", default=str(ACTIONS_OUT))
    ap.add_argument("--prune", action="store_true", help="真正删除源码里已不存在的动作（默认只报告、保留）")
    args = ap.parse_args()

    snowluma_dir = Path(args.snowluma_dir)
    if not (snowluma_dir / "packages" / "onebot" / "src" / "actions").exists():
        raise SystemExit(f"SnowLuma 源码目录无效：{snowluma_dir}")

    src = parse_source(snowluma_dir)
    print(f"从源码解析到 {len(src)} 个动作")

    out_path = Path(args.out)
    old = {}
    # 现有 risk/分类 永远从仓库里的正式 JSON 读（--out 只决定写到哪，用于 dry-run）
    if ACTIONS_OUT.exists():
        old = {a["name"]: a for a in json.loads(ACTIONS_OUT.read_text(encoding="utf-8"))["actions"]}

    merged = []
    src_names = {a["name"] for a in src}
    for a in src:
        name = a["name"]
        entry = {
            "name": name,
            "category": old[name]["category"] if name in old else a["category"],
            "description": a["description"] or (old[name]["description"] if name in old else ""),
            "risk": old[name]["risk"] if name in old else ("safe" if a["readOnly"] else "risky"),
            "params": a["params"] or (old[name]["params"] if name in old else []),
        }
        merged.append(entry)

    added = [a["name"] for a in src if a["name"] not in old]
    removed = [n for n in old if n not in src_names]
    print(f"新增动作 {len(added)}：{added}")
    print(f"疑似已删除（保留，需人工确认后再删）{len(removed)}：{removed}")

    if args.prune:
        # 显式 --prune 才真正删掉源码里已不存在的动作
        print(f"--prune：删除 {len(removed)} 个动作")
    else:
        # 保守模式：保留旧动作（解析器可能漏块，删除误伤风险高）
        merged.extend(old[n] for n in removed)

    out_path.write_text(
        json.dumps({"actions": merged}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"已写回 {out_path}（共 {len(merged)} 个动作）")


if __name__ == "__main__":
    main()
