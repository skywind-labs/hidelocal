from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient

from offline_mask.domain.errors import AppError
from offline_mask.vault.store import VaultStore
from offline_mask.web.app import create_app


def _client(tmp_path: Path) -> TestClient:
    token = "pytest-stage1-local-token"
    client = TestClient(create_app(data_dir=tmp_path / "data", static_dir=tmp_path / "static", session_token=token))
    assert client.post("/api/session", headers={"x-session-token": token}).status_code == 200
    return client


def _project(client: TestClient, name: str = "虚构验收") -> str:
    r = client.post("/api/projects", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _txt_upload(client: TestClient, pid: str, name: str, content: str):
    return client.post(f"/api/projects/{pid}/records", files={"file": (name, content.encode("utf-8"), "text/plain")})


def _pdf_bytes(lines: list[str]) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    y = 72
    for line in lines:
        page.insert_text((72, y), line, fontname="china-s", fontsize=11)
        y += 20
    raw = doc.tobytes(garbage=4, deflate=True)
    doc.close()
    return raw


def test_modes_export_false_positive_and_restore_then_restart(tmp_path: Path):
    with _client(tmp_path) as client:
        pid = _project(client)
        marker = "机密甲"
        content = (
            "普通说明 text/plain 技术栈\n"
            "客户手机 13800138000，邮箱 lin.xiaolan@example.test。\n"
            "第二处手机 13800138000 与编号 ZX-2026-0007。\n"
            "来源：内部研究，允许保留；白名单号码 13912345678。\n"
        )
        rec = _txt_upload(client, pid, "业务记录.txt", content)
        assert rec.status_code == 201, rec.text
        rid = rec.json()["recordId"]
        detail = client.get(f"/api/projects/{pid}/records/{rid}").json()
        hits = detail["hits"]
        assert any(h["value"] == "13800138000" and h["accepted"] for h in hits)
        # Standard MIME text/plain inside technical prose is not an email hit.
        assert not any(h["value"] == "text/plain" for h in hits)

        rules = {
            "extended": True,
            "custom": [{"label": "project_code", "displayLabel": "项目编号", "kind": "regex", "pattern": r"ZX-[0-9]{4}-[0-9]{4}", "priority": 40, "confidence": 0.97}],
            "whitelist": [{"kind": "literal", "pattern": "允许保留"}, {"kind": "regex", "pattern": "139[0-9]{8}"}],
        }
        saved = client.put(f"/api/projects/{pid}/rules", json=rules)
        assert saved.status_code == 200, saved.text
        saved_detail = client.get(f"/api/projects/{pid}/records/{rid}").json()
        code_hits = [h for h in saved_detail["hits"] if h["value"] == "ZX-2026-0007"]
        assert len(code_hits) == 1 and code_hits[0]["label"] == "project_code" and code_hits[0]["displayLabel"] == "项目编号"
        assert not any(h["value"] == "13912345678" for h in saved_detail["hits"])

        # Four distinct physical treatments, including partial on a repeated entity in this record.
        phones = [h for h in saved_detail["hits"] if h["value"] == "13800138000"]
        assert len(phones) == 2
        hit_edits = [
            (phones[0]["id"], {"mode": "partial"}),
            (phones[1]["id"], {"mode": "full"}),
        ]
        code_hit = next(h for h in saved_detail["hits"] if h["value"] == "ZX-2026-0007")
        email_hit = next(h for h in saved_detail["hits"] if h["value"] == "lin.xiaolan@example.test")
        for hid, body in hit_edits + [(code_hit["id"], {"mode": "blank"}), (email_hit["id"], {"mode": "alias"})]:
            rr = client.patch(f"/api/projects/{pid}/hits/{hid}/mode", json=body)
            assert rr.status_code == 200, rr.text
        rr = client.put(f"/api/projects/{pid}/entities/{email_hit['entityId']}/alias", json={"alias": "〈外部协作邮箱〉"})
        assert rr.status_code == 200, rr.text

        exported = client.post(f"/api/projects/{pid}/exports")
        assert exported.status_code == 201, exported.text
        exp = exported.json()
        out = client.get(f"/api/projects/{pid}/exports/{exp['exportId']}/files/{rid}")
        assert out.status_code == 200
        text = out.content.decode("utf-8")
        assert "13███████00" in text and "138****8000" not in text
        assert "13800138000" not in text and "lin.xiaolan@example.test" not in text and "ZX-2026-0007" not in text
        assert "███████████" in text and "〈外部协作邮箱〉" in text and "内部研究，允许保留" in text
        # Partial/full/blank are irreversible by the alias map. Only alias-mode email is mapped.
        mapping = json.loads(Path(exp["mappingPath"]).read_text(encoding="utf-8"))
        assert [item["mainAlias"] for item in mapping["entities"]] == ["〈外部协作邮箱〉"]
        external = text.replace("〈外部协作邮箱〉", "请通过该邮箱联系")
        restored = client.post(f"/api/projects/{pid}/restore", json={"text": external, "exportId": exp["exportId"]})
        assert restored.status_code == 200, restored.text
        rr = restored.json()
        assert "请通过该邮箱联系" in rr["text"] and "13███████00" in rr["text"]
        assert "lin.xiaolan@example.test" not in rr["text"]

        # Vault ciphertext must not expose source text, values, aliases or keys on disk.
        vault_blob = b"".join(p.read_bytes() for p in (tmp_path / "data" / "vault").rglob("*.vault"))
        for witness in ["13800138000", "lin.xiaolan@example.test", "ZX-2026-0007", "〈外部协作邮箱〉", "客户手机"]:
            assert witness.encode("utf-8") not in vault_blob
        # Restart restores editable state: hits, manual modes, custom alias, rules, exports and source material.
        replay = VaultStore(tmp_path / "data")
        try:
            loaded = replay.get(pid)
            assert loaded.revision > 0 and loaded.rules["extended"] is True
            assert len(loaded.rules["custom"]) == 1 and len(loaded.rules["whitelist"]) == 2
            assert loaded.exports[exp["exportId"]].mapping["entities"][0]["mainAlias"] == "〈外部协作邮箱〉"
            loaded_hits = loaded.records[rid].hits.values()
            assert sum(h.mode == "partial" for h in loaded_hits) == 1
            assert sum(h.mode == "full" for h in loaded_hits) == 1
            assert sum(h.mode == "blank" for h in loaded_hits) == 1
            assert replay.restore(pid, external, export_id=exp["exportId"])["text"] == rr["text"]
            # A second export after restart still emits the same source semantics.
            again = replay.export(pid)
            assert again["exportId"] and Path(again["mappingPath"]).is_file()
        finally:
            replay.close()


def test_mixed_export_mapping_eligibility_is_per_file_and_file_restore(tmp_path: Path):
    with _client(tmp_path) as client:
        pid = _project(client, "文件还原")
        txt = _txt_upload(client, pid, "说明.txt", "机主 13800138000，项目代号 ZX-2026-0007。\n")
        assert txt.status_code == 201
        rid_txt = txt.json()["recordId"]
        pdf = client.post(f"/api/projects/{pid}/records", files={"file": ("证据.pdf", _pdf_bytes(["虚构记录", "电话 13800138000"], ), "application/pdf")})
        assert pdf.status_code == 201, pdf.text
        rid_pdf = pdf.json()["recordId"]
        detail = client.get(f"/api/projects/{pid}/records/{rid_txt}").json()
        hid = detail["hits"][0]["id"]
        # txt alias, pdf blank: per-file mapping eligibility should differ.
        rr = client.patch(f"/api/projects/{pid}/hits/{hid}/mode", json={"mode": "alias"})
        assert rr.status_code == 200
        pdf_detail = client.get(f"/api/projects/{pid}/records/{rid_pdf}").json()
        rr = client.patch(f"/api/projects/{pid}/hits/{pdf_detail['hits'][0]['id']}/mode", json={"mode": "blank"})
        assert rr.status_code == 200
        exp_client = client.post(f"/api/projects/{pid}/exports")
        assert exp_client.status_code == 201, exp_client.text
        exp = exp_client.json()
        manifest = json.loads(Path(exp["manifestPath"]).read_text(encoding="utf-8"))
        by_rid = {f["recordId"]: f for f in manifest["files"]}
        assert by_rid[rid_txt].get("mappingEligible") is True
        assert not by_rid[rid_pdf].get("mappingEligible", False)
        red = client.get(f"/api/projects/{pid}/exports/{exp['exportId']}/files/{rid_txt}").content
        # Direct multipart file restore (alias tokens -> originals).
        restored = client.post(f"/api/projects/{pid}/restore-file", data={"recordId": rid_txt, "exportId": exp["exportId"]}, files={"file": ("说明.txt", red, "text/plain")})
        assert restored.status_code == 200, restored.text
        assert "13800138000" in restored.content.decode("utf-8")
        # PDF physical output is still non-restorable at file level.
        pdfred = client.get(f"/api/projects/{pid}/exports/{exp['exportId']}/files/{rid_pdf}").content
        no = client.post(f"/api/projects/{pid}/restore-file", data={"recordId": rid_pdf}, files={"file": ("证据.pdf", pdfred, "application/pdf")})
        assert no.status_code == 415
        # Rule endpoint rejects unsafe nested quantifier.
        bad = client.put(f"/api/projects/{pid}/rules", json={"extended": True, "custom": [{"label": "bad_regex", "displayLabel": "坏正则", "kind": "regex", "pattern": "(a+)+$"}], "whitelist": []})
        assert bad.status_code == 422
