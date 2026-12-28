"""Legacy .ppt -> editable .pptx adapter tests that run without desktop Office.

The native PowerPoint integration is covered separately by test_phase2_formats.py.
Here a deterministic local converter stub supplies the modern OOXML fixture so the
adapter contract and the complete offline API export/restore loop stay testable in CI.
"""
from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from offline_mask.engines.legacy import LEGACY_FORMATS
from offline_mask.engines.pptx import PptxEngine
from offline_mask.web.app import create_app

TOKEN = "pytest-legacy-ppt-adapter"
FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_presentation.pptx"


def test_legacy_ppt_adapter_produces_editable_redacted_pptx(tmp_path: Path, monkeypatch):
    assert LEGACY_FORMATS["ppt"] == "pptx"
    calls: list[tuple[str, str, str]] = []

    def fake_legacy_convert(source: Path, fmt: str, dest: Path) -> Path:
        calls.append((source.suffix, fmt, dest.suffix))
        shutil.copyfile(FIXTURE, dest)
        return dest

    # The vault stores the imported helper directly; patch this process's adapter.
    monkeypatch.setattr("offline_mask.vault.store.convert_legacy_office", fake_legacy_convert)
    original_ppt = b"SYNTHETIC-LEGACY-PPT-FIXTURE-NOT-REAL-OLE"
    src = tmp_path / "旧版演示_虚构.ppt"
    src.write_bytes(original_ppt)
    app = create_app(tmp_path / "data", session_token=TOKEN)
    with TestClient(app) as client:
        assert client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
        created = client.post(
            "/api/projects",
            json={"name": "旧版演示可编辑验收（虚构）", "keywords": ["星海计划", "晨星科技"]},
        )
        assert created.status_code == 201
        pid = created.json()["id"]
        with src.open("rb") as handle:
            uploaded = client.post(
                f"/api/projects/{pid}/records",
                files={"file": ("旧版演示_虚构.ppt", handle, "application/vnd.ms-powerpoint")},
            )
        assert uploaded.status_code == 201, uploaded.text
        payload = uploaded.json()
        assert payload["format"] == "pptx"
        assert payload["name"] == "旧版演示_虚构.pptx"
        assert calls and calls[0][0] == ".ppt" and calls[0][1] == "ppt" and calls[0][2] == ".pptx"
        assert any("可编辑的 .pptx" in warning and "脱敏 .pptx" in warning for warning in payload["warnings"])

        detail = client.get(f"/api/projects/{pid}/records/{payload['recordId']}").json()
        assert detail["record"]["format"] == "pptx"
        values = {hit["value"] for hit in detail["hits"]}
        assert {"星海计划", "晨星科技", "13800138000", "lin.xiaolan@example.test"} <= values

        exported = client.post(f"/api/projects/{pid}/exports")
        assert exported.status_code == 201, exported.text
        info = exported.json()
        entry = info["files"][0]
        assert entry["format"] == "pptx" and entry["relativePath"].endswith(".pptx")
        out = Path(info["redactedDirectory"]) / entry["relativePath"]
        with zipfile.ZipFile(out) as archive:
            assert archive.testzip() is None
            names = set(archive.namelist())
            assert "ppt/presentation.xml" in names and "ppt/slides/slide1.xml" in names
            assert not any(name.startswith("ppt/media/") or "notesSlides/" in name for name in names)
        text = "\n".join(unit.text for unit in PptxEngine().extract(out).units)
        for secret in ("星海计划", "晨星科技", "13800138000", "lin.xiaolan@example.test"):
            assert secret not in text and secret.encode("utf-8") not in out.read_bytes()
        aliases = sorted(set(re.findall(r"〈[^〉]+〉", text)))
        assert len(aliases) == 4 and "虚构演示" in text

        mapping = client.get(f"/api/projects/{pid}/exports/{info['exportId']}/mapping")
        assert mapping.status_code == 200
        for secret in ("星海计划", "晨星科技", "13800138000", "lin.xiaolan@example.test"):
            assert secret not in mapping.text
        restored = client.post(
            f"/api/projects/{pid}/restore",
            json={"exportId": info["exportId"], "text": "外部回复：" + "；".join(aliases)},
        )
        assert restored.status_code == 200, restored.text
        recovered = set(re.findall(r"星海计划|晨星科技|13800138000|lin\.xiaolan@example\.test", restored.json()["text"]))
        assert recovered == {"星海计划", "晨星科技", "13800138000", "lin.xiaolan@example.test"}

        # The redacted native PPTX can itself be restored into an editable deck.
        with out.open("rb") as handle:
            restored_file = client.post(
                f"/api/projects/{pid}/restore-file",
                data={"recordId": entry["recordId"], "exportId": info["exportId"]},
                files={"file": ("脱敏副本.pptx", handle, "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
            )
        assert restored_file.status_code == 200, restored_file.text
        restored_path = tmp_path / "restored-editable.pptx"
        restored_path.write_bytes(restored_file.content)
        restored_text = "\n".join(unit.text for unit in PptxEngine().extract(restored_path).units)
        for secret in ("星海计划", "晨星科技", "13800138000", "lin.xiaolan@example.test"):
            assert secret in restored_text

    # Only the synthetic input bytes were read; the conversion stub never rewrote it.
    assert src.read_bytes() == original_ppt
