from __future__ import annotations

import json
from pathlib import Path

from docx import Document
from openpyxl import Workbook

from offline_mask.cli import main


def test_cli_batch_mask_text_restore_and_private_audit(tmp_path: Path, capsys):
    incoming, out, data = tmp_path / "incoming", tmp_path / "out", tmp_path / "vault"
    incoming.mkdir()
    source = "项目星海计划由林晓岚负责，手机 13800138000，邮箱 lin.xiaolan@example.test。"
    d = Document()
    d.add_paragraph(source)
    d.save(incoming / "brief.docx")
    w = Workbook()
    s = w.active
    s["A1"], s["B1"], s["C1"] = "星海计划", "13800138000", "13800138000"
    s["A2"], s["B2"], s["C2"] = "备注", "林晓岚", "lin.xiaolan@example.test"
    w.save(incoming / "ledger.xlsx")

    code = main(["--data-dir", str(data), "mask", str(incoming), "--out", str(out),
                 "--keyword", "星海计划，林晓岚", "--json"])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["done"] == 2 and report["failed"] == 0
    assert {f["name"] for f in report["items"]} == {"brief.docx", "ledger.xlsx"}
    assert report["entityCount"] >= 4 and (out / "batch-report.json").is_file()
    mapping_path = out / "private" / "代号映射.json"
    assert mapping_path.is_file()
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    for secret in ("13800138000", "lin.xiaolan@example.test", "星海计划", "林晓岚"):
        assert secret not in mapping_path.read_text(encoding="utf-8")
    exported_text = []
    for doc in (out / "documents").iterdir():
        if doc.suffix == ".docx":
            exported_text = [p.text for p in Document(doc).paragraphs]
        elif doc.suffix == ".xlsx":
            ws = __import__("openpyxl").load_workbook(doc, data_only=True).worksheets[0]
            exported_text = [str(value) for row in ws.iter_rows(values_only=True) for value in row if value]
    joined = "\n".join(exported_text)
    for secret in ("13800138000", "lin.xiaolan@example.test", "星海计划", "林晓岚"):
        assert secret not in joined

    reply = tmp_path / "ai-reply.txt"
    reply.write_text(joined + "\n未知占位〈不存在〉保持。", encoding="utf-8")
    restored = tmp_path / "restored.txt"
    code = main(["--data-dir", str(data), "restore", report["projectId"], "--input", str(reply),
                 "--output", str(restored)])
    assert code == 0
    meta = json.loads(capsys.readouterr().err.strip())
    assert meta["usedAliases"] >= 4 and meta["replaced"] >= 5
    text = restored.read_text(encoding="utf-8")
    for secret in ("13800138000", "lin.xiaolan@example.test", "星海计划", "林晓岚"):
        assert secret in text
    assert "〈不存在〉" in text

    audit = data / "audit.jsonl"
    rows = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines() if line]
    actions = {row["action"] for row in rows}
    assert {"project.created", "record.imported", "keywords.updated", "export.created", "text.restored"} <= actions
    raw_audit = audit.read_text(encoding="utf-8")
    for secret in ("13800138000", "lin.xiaolan@example.test", "星海计划", "林晓岚", "〈手机号1〉"):
        assert secret not in raw_audit
    assert all(row["time"].endswith("+00:00") for row in rows)


def test_cli_batch_reports_failures_and_continues(tmp_path: Path, capsys):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    (incoming / "note.txt").write_text("联系人 13800138000", encoding="utf-8")
    (incoming / "unsupported.xyz").write_text("not a document", encoding="utf-8")
    code = main(["--data-dir", str(tmp_path / "vault"), "mask", str(incoming / "note.txt"),
                 str(incoming / "unsupported.xyz"), str(incoming / "missing.txt"), "--json"])
    assert code == 1
    report = json.loads(capsys.readouterr().out)
    assert report["done"] == 1 and report["failed"] == 2
    states = {Path(item["name"]).name: item["state"] for item in report["items"]}
    assert states == {"note.txt": "done", "unsupported.xyz": "failed", "missing.txt": "failed"}
