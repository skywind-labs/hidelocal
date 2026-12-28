"""Local Office integration for legacy input adapters (synthetic fixtures only)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient

from offline_mask.web.app import create_app


pytestmark = pytest.mark.skipif(
    os.environ.get("OFFLINE_MASK_TEST_OFFICE") != "1" or os.name != "nt",
    reason="需要本机桌面 Office，设置 OFFLINE_MASK_TEST_OFFICE=1 后运行",
)

TOKEN = "pytest-phase2-local-office"


@pytest.fixture
def client(tmp_path: Path):
    with TestClient(create_app(tmp_path / "data", session_token=TOKEN)) as c:
        assert c.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
        yield c


def _make_pptx(path: Path, legacy: bool = False) -> None:
    """Create a fictional slide deck in an isolated child process (COM teardown safe)."""

    script = Path(__file__).resolve().parents[1] / "scripts" / "make_ppt_fixture.py"
    command = [sys.executable, "-X", "utf8", str(script), str(path)]
    if legacy:
        command.append("--legacy")
    done = subprocess.run(command, capture_output=True, text=True, timeout=90)
    assert done.returncode == 0, (done.returncode, done.stdout[-500:], done.stderr[-1000:])


def test_rtf_via_word_com_to_redacted_docx(client: TestClient, tmp_path: Path):
    src = tmp_path / "虚构往来.rtf"
    # ASCII RTF avoids any third-party converter; Word itself performs local conversion.
    src.write_text(
        r"{\rtf1\ansi\deff0 {\fonttbl{\f0 Calibri;}}\f0\fs24 Internal demo: phone 13800138000 email lin.xiaolan@example.test\par}",
        encoding="ascii",
    )
    source_hash = hashlib.sha256(src.read_bytes()).hexdigest()
    pid = client.post("/api/projects", json={"name": "RTF 本地适配（虚构）"}).json()["id"]
    with src.open("rb") as handle:
        uploaded = client.post(f"/api/projects/{pid}/records", files={"file": (src.name, handle)})
    assert uploaded.status_code == 201, uploaded.text
    payload = uploaded.json()
    detail = client.get(f"/api/projects/{pid}/records/{payload['recordId']}").json()
    assert detail["record"]["format"] == "docx"
    assert any("旧格式 .rtf" in warning and ".docx" in warning for warning in detail["record"]["warnings"])
    assert {"13800138000", "lin.xiaolan@example.test"} <= {h["value"] for h in detail["hits"]}
    exported = client.post(f"/api/projects/{pid}/exports")
    assert exported.status_code == 201, exported.text
    exp = exported.json()
    out = Path(exp["redactedDirectory"]) / exp["files"][0]["relativePath"]
    assert out.suffix == ".docx"
    text = "\n".join(x.text for x in Document(out).paragraphs)
    for original in ("13800138000", "lin.xiaolan@example.test"):
        assert original not in text
    assert "〈手机号" in text and "〈邮箱" in text
    assert hashlib.sha256(src.read_bytes()).hexdigest() == source_hash


@pytest.mark.parametrize("suffix,legacy", [(".ppt", True), (".pptx", False)])
def test_powerpoint_local_export_stays_editable_and_redacted(client: TestClient, tmp_path: Path, suffix: str, legacy: bool):
    src = tmp_path / f"星海计划_虚构演示{suffix}"
    _make_pptx(src, legacy=legacy)
    assert src.is_file() and src.stat().st_size > 0
    source_hash = hashlib.sha256(src.read_bytes()).hexdigest()
    pid = client.post("/api/projects", json={"name": f"PPT 本地适配（虚构）{suffix}", "keywords": ["星海计划", "晨星科技"]}).json()["id"]
    with src.open("rb") as handle:
        uploaded = client.post(f"/api/projects/{pid}/records", files={"file": (src.name, handle)})
    assert uploaded.status_code == 201, uploaded.text
    payload = uploaded.json()
    detail = client.get(f"/api/projects/{pid}/records/{payload['recordId']}").json()
    assert detail["record"]["format"] == "pptx"
    if legacy:
        assert payload["name"].endswith(".pptx")
        assert any("可编辑的 .pptx" in warning and "脱敏 .pptx" in warning for warning in detail["record"]["warnings"])
    else:
        assert payload["name"].endswith(".pptx")
    values = {h["value"] for h in detail["hits"]}
    assert {"星海计划", "晨星科技", "13800138000", "lin.xiaolan@example.test"} <= values, values
    exported = client.post(f"/api/projects/{pid}/exports")
    assert exported.status_code == 201, exported.text
    exp = exported.json()
    entry = exp["files"][0]
    assert entry["format"] == "pptx" and entry["relativePath"].endswith(".pptx")
    if legacy:
        assert any("可编辑的 .pptx" in warning for warning in entry["warnings"])
    out = Path(exp["redactedDirectory"]) / entry["relativePath"]
    from offline_mask.engines.pptx import PptxEngine

    text = "\n".join(unit.text for unit in PptxEngine().extract(out).units)
    for original in ("星海计划", "晨星科技", "13800138000", "lin.xiaolan@example.test"):
        assert original not in text, (original, text)
        assert original.encode("utf-8") not in out.read_bytes()
    aliases = sorted(set(re.findall(r"〈[^〉]+〉", text)))
    assert len(aliases) == 4 and "虚构演示" in text, (aliases, text)
    assert zipfile_is_valid_pptx(out)
    assert hashlib.sha256(src.read_bytes()).hexdigest() == source_hash
    manifest = json.loads(Path(exp["manifestPath"]).read_text(encoding="utf-8"))
    assert manifest["files"][0]["recordId"] == payload["recordId"]
    restored = client.post(
        f"/api/projects/{pid}/restore",
        json={"exportId": exp["exportId"], "text": "外部回复：" + "；".join(aliases)},
    )
    assert restored.status_code == 200, restored.text
    assert {"星海计划", "晨星科技", "13800138000", "lin.xiaolan@example.test"} <= set(
        re.findall(r"星海计划|晨星科技|13800138000|lin\.xiaolan@example\.test", restored.json()["text"])
    )


def zipfile_is_valid_pptx(path: Path) -> bool:
    import zipfile

    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        return (
            archive.testzip() is None
            and "ppt/presentation.xml" in names
            and any(name.startswith("ppt/slides/slide") and name.endswith(".xml") for name in names)
            and not any(name.lower().endswith((".bin", ".vba", ".emf")) for name in names)
        )
