from __future__ import annotations

import io
import zipfile

import pytest

from lumina.agent.file_inspector import inspect_file_tool


@pytest.mark.asyncio
async def test_inspect_file_reads_zip_readme_and_specific_entry(monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("README.md", "# 违规处理与下架助手\n本插件只接受 SKC，不处理 SPU 或 SKU。")
        zf.writestr("manifest.json", '{"name": "TEMU 下架助手", "version": "1.6.0"}')
        zf.writestr("src/window/index.html", "<button>批量下架</button>")
    zip_bytes = buf.getvalue()

    class FakeOneBot:
        async def call_action(self, action: str, params: dict):
            assert action == "get_msg"
            assert params["message_id"] == -1143195955
            return {
                "message_id": -1143195955,
                "message": [
                    {
                        "type": "file",
                        "data": {
                            "name": "违规处理下架助手-1.6.0.zip",
                            "file_size": len(zip_bytes),
                            "url": "https://njc-download.ftn.qq.com/ftn_handler/plugin.zip",
                        },
                    }
                ],
            }

    async def fake_download(url: str, max_bytes: int = 25 * 1024 * 1024) -> tuple[bytes, str]:
        return zip_bytes, "违规处理下架助手-1.6.0.zip"

    monkeypatch.setattr("lumina.agent.file_inspector._download_public_url", fake_download)

    tool = inspect_file_tool(FakeOneBot())
    res = await tool.run({"message_id": -1143195955}, None, {"group_id": 1139553374})
    assert res["kind"] == "zip"
    assert "README.md" in res["entries"]
    assert "本插件只接受 SKC" in res["extracted_docs"]["README.md"]
    assert "1.6.0" in res["extracted_docs"]["manifest.json"]

    # Reading a specific inner file inside the zip
    res_entry = await tool.run(
        {"message_id": -1143195955, "entry_path": "src/window/index.html"},
        None,
        {"group_id": 1139553374},
    )
    assert "批量下架" in res_entry["content"]


@pytest.mark.asyncio
async def test_inspect_file_blocks_private_loopback_ssrf():
    class DummyOneBot:
        async def call_action(self, action: str, params: dict):
            return {}

    tool = inspect_file_tool(DummyOneBot())
    for bad_url in [
        "http://127.0.0.1:8081/api/config",
        "http://localhost:8790/mcp",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.1.1/admin",
        "http://198.18.0.1/direct-fake-ip-literal",
        "file:///etc/passwd",
    ]:
        res = await tool.run({"url": bad_url}, None, {})
        assert "error" in res


def test_validate_public_url_allows_clash_fake_ip_for_public_domain(monkeypatch):
    from lumina.agent.file_inspector import _validate_public_url

    # Public domain resolved via Clash Fake-IP DNS (198.18.0.0/15) must be allowed
    monkeypatch.setattr(
        "socket.getaddrinfo",
        lambda host, port: [(2, 1, 6, "", ("198.18.0.55", port))],
    )
    assert _validate_public_url("https://njc-download.ftn.qq.com/ftn_handler/abc") is None
    # Literal IP in 198.18.0.0/15 without a public domain is still blocked
    assert _validate_public_url("http://198.18.0.55/admin") is not None
