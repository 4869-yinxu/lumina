from __future__ import annotations

import asyncio
import io
import ipaddress
import socket
import urllib.parse
import zipfile
from pathlib import Path

import httpx

from lumina.tools.registry import Tool

_MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024
_MAX_ENTRY_BYTES = 2 * 1024 * 1024
_MAX_TEXT_CHARS = 30000

_TEXT_EXTS = {
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".csv",
    ".tsv",
    ".py",
    ".js",
    ".ts",
    ".html",
    ".htm",
    ".css",
    ".xml",
    ".ini",
    ".toml",
    ".cfg",
}

_BLOCKED_HOSTS = {
    "localhost",
    "host.docker.internal",
    "gateway.docker.internal",
    "metadata.google.internal",
}


_CLASH_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")
_LAN_NETS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("fc00::/7"),
)


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address, *, is_literal_ip_host: bool) -> bool:
    if (
        ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    ):
        return True
    if any(ip_obj in net for net in _LAN_NETS):
        return True
    # macOS / Docker Clash TUN Fake-IP DNS assigns 198.18.0.0/15 to public domains;
    # allow it ONLY when the URL host is a real public domain name, never a literal IP.
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CLASH_FAKE_IP_NET:
        return is_literal_ip_host
    if ip_obj.is_private or ip_obj.is_reserved:
        return True
    return False


def _validate_public_url(url: str) -> str | None:
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception as e:  # noqa: BLE001
        return f"URL 解析失败: {e}"
    if parsed.scheme not in ("http", "https"):
        return f"仅允许 http/https URL，拒绝协议: {parsed.scheme or 'empty'}"
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return "URL 缺少主机名"
    if host in _BLOCKED_HOSTS or host.endswith(".local") or host.endswith(".internal") or "." not in host:
        return f"安全策略拒绝访问内网/宿主机地址: {host}"
    is_literal_ip = False
    try:
        lit_ip = ipaddress.ip_address(host)
        is_literal_ip = True
        if _is_forbidden_ip(lit_ip, is_literal_ip_host=True):
            return f"安全策略拒绝访问私有/回环 IP: {host}"
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as e:
        return f"域名解析失败 ({host}): {e}"
    for info in infos:
        ip_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if _is_forbidden_ip(ip_obj, is_literal_ip_host=is_literal_ip):
            return f"安全策略拒绝访问私有/回环 IP: {ip_str}"
    return None


async def _download_public_url(
    url: str, max_bytes: int = _MAX_DOWNLOAD_BYTES
) -> tuple[bytes, str]:
    loop = asyncio.get_running_loop()
    err = await loop.run_in_executor(None, _validate_public_url, url)
    if err:
        raise ValueError(err)

    parsed_name = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path)).name
    chunks: list[bytes] = []
    total = 0
    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as hc:
        async with hc.stream("GET", url) as resp:
            if resp.url and str(resp.url) != url:
                redir_err = await loop.run_in_executor(
                    None, _validate_public_url, str(resp.url)
                )
                if redir_err:
                    raise ValueError(redir_err)
            resp.raise_for_status()
            cd = resp.headers.get("content-disposition", "")
            if "filename=" in cd:
                parsed_name = cd.split("filename=")[-1].strip("\"' ") or parsed_name
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"文件体积超过上限 ({max_bytes // (1024 * 1024)}MB)")
                chunks.append(chunk)
    return b"".join(chunks), parsed_name or "downloaded_file"


def _decode_bytes(raw: bytes) -> str:
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _entry_priority(name: str) -> tuple[int, str]:
    low = name.lower()
    base = Path(low).name
    if base.startswith("readme") or "说明" in base or "教程" in base or "手册" in base:
        return (0, name)
    if base in ("manifest.json", "package.json"):
        return (1, name)
    if low.endswith((".md", ".txt")):
        return (2, name)
    if low.endswith((".html", ".htm")):
        return (3, name)
    if low.endswith((".json", ".yaml", ".yml")):
        return (4, name)
    return (9, name)


def _inspect_zip_bytes(
    data: bytes, file_name: str, entry_path: str = ""
) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        entries = [i.filename for i in infos[:200]]

        if entry_path:
            target = next((i for i in infos if i.filename == entry_path), None)
            if target is None:
                target = next(
                    (i for i in infos if i.filename.lower().endswith(entry_path.lower())),
                    None,
                )
            if target is None:
                return {
                    "error": f"压缩包内未找到文件: {entry_path}",
                    "entries": entries,
                }
            if target.file_size > _MAX_ENTRY_BYTES:
                return {
                    "error": f"目标文件过大 ({target.file_size} bytes)",
                    "entries": entries,
                }
            content = _decode_bytes(zf.read(target.filename))[:_MAX_TEXT_CHARS]
            return {
                "kind": "zip_entry",
                "file_name": file_name,
                "entry_path": target.filename,
                "content": content,
                "entries": entries,
            }

        candidates = []
        for info in infos:
            low = info.filename.lower()
            if (
                "node_modules/" in low
                or low.startswith("__macosx/")
                or low.endswith(".min.js")
                or low.endswith(".map")
                or info.file_size > _MAX_ENTRY_BYTES
            ):
                continue
            ext = Path(low).suffix
            if ext in _TEXT_EXTS and _entry_priority(info.filename)[0] < 9:
                candidates.append(info)

        candidates.sort(key=lambda i: _entry_priority(i.filename))
        extracted: dict[str, str] = {}
        budget = _MAX_TEXT_CHARS
        for info in candidates[:6]:
            if budget <= 0:
                break
            txt = _decode_bytes(zf.read(info.filename)).strip()
            if not txt:
                continue
            snippet = txt[: min(len(txt), budget, 12000)]
            extracted[info.filename] = snippet
            budget -= len(snippet)

        return {
            "kind": "zip",
            "file_name": file_name,
            "total_files": len(infos),
            "entries": entries,
            "extracted_docs": extracted,
            "hint": "如需继续查看 entries 中的某个具体源码/页面文件（如 window.js 等），可再次调用 inspect_file 并传入 entry_path。",
        }


def inspect_file_tool(client) -> Tool:
    async def run(arguments: dict, context: dict | None = None) -> dict:
        ctx = context or {}
        mid = arguments.get("message_id")
        url = str(arguments.get("url") or "").strip()
        entry_path = str(arguments.get("entry_path") or "").strip()
        file_name = str(arguments.get("file_name") or "").strip()

        if not url and mid is not None:
            try:
                msg_data = await client.call_action("get_msg", {"message_id": int(mid)})
            except Exception as e:  # noqa: BLE001
                return {"error": f"通过 message_id={mid} 获取文件消息失败: {e}"}
            segs = (msg_data or {}).get("message") if isinstance(msg_data, dict) else None
            file_seg = next(
                (s for s in (segs or []) if isinstance(s, dict) and s.get("type") == "file"),
                None,
            )
            if not file_seg:
                return {"error": f"消息 message_id={mid} 中未找到群文件/附件段"}
            fdata = file_seg.get("data") or {}
            file_name = file_name or str(fdata.get("name") or fdata.get("file") or "file")
            url = str(fdata.get("url") or "").strip()
            if not url and fdata.get("file_id") and ctx.get("group_id"):
                try:
                    u_res = await client.call_action(
                        "get_group_file_url",
                        {
                            "group_id": int(ctx["group_id"]),
                            "file_id": str(fdata["file_id"]),
                            "busid": int(fdata.get("busid") or 102),
                        },
                    )
                    if isinstance(u_res, dict):
                        url = str(u_res.get("url") or "").strip()
                except Exception:  # noqa: BLE001
                    pass

        if not url:
            return {"error": "请提供包含文件的 message_id 或有效的 http/https 下载 url"}

        try:
            raw_bytes, dl_name = await _download_public_url(url)
        except Exception as e:  # noqa: BLE001
            return {"error": f"读取文件失败: {e}"}

        fname = file_name or dl_name
        low_name = fname.lower()
        if low_name.endswith(".zip") or raw_bytes[:4] == b"PK\x03\x04":
            try:
                return _inspect_zip_bytes(raw_bytes, fname, entry_path=entry_path)
            except zipfile.BadZipFile as e:
                return {"error": f"ZIP 压缩包损坏或无法解压: {e}"}

        ext = Path(low_name).suffix
        if ext in _TEXT_EXTS:
            return {
                "kind": "text",
                "file_name": fname,
                "content": _decode_bytes(raw_bytes)[:_MAX_TEXT_CHARS],
            }

        return {
            "kind": "binary_doc",
            "file_name": fname,
            "size_bytes": len(raw_bytes),
            "url": url,
            "hint": "该文件为二进制/Office/PDF 文档；若是 PDF/Word/PPT/图片，可调用 search_tools 解锁 MinerU 的 parse_documents 解析正文。",
        }

    return Tool(
        name="inspect_file",
        description=(
            "检查并读取群聊/引用消息上传的 .zip 压缩包（如浏览器插件包、代码包）或文本文件（.md/.txt/.json/.csv/.html/.js 等）。"
            "传入包含文件的 message_id（或下载 url），自动列出压缩包目录并提取其中的 README.md、说明文档、manifest.json 与核心页面结构；"
            "传入 entry_path 可继续读取压缩包内任意指定文件。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "message_id": {
                    "type": "integer",
                    "description": "上传该文件的群消息 message_id（如引用消息或本群最近聊天流中的 message_id）",
                },
                "url": {
                    "type": "string",
                    "description": "可选：文件的直接下载 URL（未传 message_id 时使用）",
                },
                "entry_path": {
                    "type": "string",
                    "description": "可选：当文件为 .zip 时，指定读取压缩包内的具体文件路径（如 src/window/window.js）",
                },
            },
            "required": [],
        },
        risk="safe",
        category="文件与知识库",
        run_func=run,
    )
