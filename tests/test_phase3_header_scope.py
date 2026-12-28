"""阶段 1 规则作用域：表头整格匹配、逐表独立、数据行限制、刷新与持久化。"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from offline_mask.domain.contracts import Unit
from offline_mask.domain.errors import AppError
from offline_mask.domain.rule_dsl import build_rule_scope_map, compile_project_rules, normalize_rules
from offline_mask.vault.persistence import VaultPersistence
from offline_mask.web.app import create_app


TOKEN = "pytest-phase3-local-scope"


def _client(data_dir: Path) -> TestClient:
    client = TestClient(create_app(data_dir, session_token=TOKEN))
    client.__enter__()
    assert client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
    return client


def _custom(label: str, display: str, kind: str, pattern: str, target: str = "all", header: dict | None = None) -> dict:
    return {
        "label": label,
        "displayLabel": display,
        "kind": kind,
        "pattern": pattern,
        "priority": 80,
        "confidence": 0.94,
        "target": target,
        "header": header,
    }


def _make_scoped_workbook(path: Path) -> None:
    wb = Workbook()
    first = wb.active
    first.title = "名册"
    first.append(["WH-001 标题"])
    first.append(["姓名", "员工编号", "备注"])
    first.append(["甲", "EMP-101", "入口甲 WH-003"])
    first.append(["乙", "EMP-102", "入口乙 WH-004"])
    second = wb.create_sheet("分表")
    second.append(["备注", "员工编号", "其他"])
    second.append(["WH-002 表头区", "EMP-202", "WH-009"])
    second.append(["入口丙 WH-005", "EMP-203", "EMP-303"])
    wb.save(path)


def _scope_rules() -> dict:
    return normalize_rules(
        {
            "extended": False,
            "custom": [
                _custom("emp_code", "员工编号", "regex", r"EMP-[0-9]{3}", "spreadsheet", {"pattern": "员工编号", "matchType": "plainText", "searchRows": 2}),
                _custom("entry_mark", "入口标记", "keyword", "入口", "spreadsheet", {"pattern": "备注", "matchType": "plainText", "searchRows": 2}),
                _custom("whole_col", "全列编号", "regex", r"WH-[0-9]{3}", "spreadsheet", {"pattern": "", "matchType": "plainText", "searchRows": 2}),
            ],
            "whitelist": [],
        }
    )


def test_normalize_scope_rules_validation_and_matchers():
    rules = _scope_rules()
    assert [item["target"] for item in rules["custom"]] == ["spreadsheet", "spreadsheet", "spreadsheet"]
    assert rules["custom"][2]["header"] == {"pattern": "", "matchType": "plainText", "searchRows": 2}
    # 旧项目显式缺少 target/header 时保持全文默认语义。
    legacy = {"custom": [_custom("legacy_rule", "旧规则", "regex", "ZX-[0-9]{3}")]}
    legacy["custom"][0].pop("target")
    legacy["custom"][0].pop("header")
    compiled, _ = compile_project_rules(normalize_rules(legacy))
    assert compiled[0].target == "all" and compiled[0].header is None
    invalid_cases = [
        {"target": "all"},
        {"target": "unknown"},
        {"target": "text", "header": {"pattern": "备注", "matchType": "plainText", "searchRows": 1}},
        {"target": "spreadsheet", "header": {"pattern": "备注", "matchType": "plainText", "searchRows": 0}},
        {"target": "spreadsheet", "header": {"pattern": "备注", "matchType": "plainText", "searchRows": 101}},
        {"target": "spreadsheet", "header": {"pattern": "备注", "matchType": "plainText", "searchRows": True}},
        {"target": "spreadsheet", "header": {"pattern": "", "matchType": "regex", "searchRows": 1}},
        {"target": "spreadsheet", "header": {"pattern": "(a+)+$", "matchType": "regex", "searchRows": 1}},
        {"target": "spreadsheet", "header": {"pattern": "x", "matchType": "contains", "searchRows": 1}},
    ]
    for patch in invalid_cases:
        item = _custom("invalid_case", "无效规则", "regex", r"EMP-[0-9]{3}", "spreadsheet", {"pattern": "备注", "matchType": "plainText", "searchRows": 1})
        item.update(patch)
        with pytest.raises(AppError) as exc:
            normalize_rules({"custom": [item]})
        assert exc.value.code == "INVALID_RULE"


def test_header_wildcard_regex_whole_cell_and_text_target_use_unit_metadata():
    units = [
        Unit("h1", "xlsx_cell", "A1", "Employee ID", {"sheet_id": "sheet:0", "row": 0, "col": 0}),
        Unit("h2", "xlsx_cell", "B1", "Other", {"sheet_id": "sheet:0", "row": 0, "col": 1}),
        Unit("d1", "xlsx_cell", "A2", "EMP-111", {"sheet_id": "sheet:0", "row": 1, "col": 0}),
        Unit("d2", "xlsx_cell", "B2", "EMP-222", {"sheet_id": "sheet:0", "row": 1, "col": 1}),
        Unit("t1", "text", "正文", "EMP-333"),
    ]
    rules = normalize_rules(
        {
            "custom": [
                _custom("wild_name", "通配表头", "regex", r"EMP-[0-9]{3}", "spreadsheet", {"pattern": "employee *", "matchType": "wildcard", "searchRows": 1}),
                _custom("regex_name", "正则表头", "regex", r"EMP-[0-9]{3}", "spreadsheet", {"pattern": r"Employee\s+(ID|No)", "matchType": "regex", "searchRows": 1}),
                _custom("text_only", "仅正文", "regex", r"EMP-[0-9]{3}", "text"),
            ]
        }
    )
    scope = build_rule_scope_map(units, rules)
    assert scope is not None
    wildcard_id = next(item.id for item in compile_project_rules(rules)[0] if item.label == "wild_name")
    regex_id = next(item.id for item in compile_project_rules(rules)[0] if item.label == "regex_name")
    text_id = next(item.id for item in compile_project_rules(rules)[0] if item.label == "text_only")
    assert {wildcard_id, regex_id} <= scope["d1"]
    assert not ({wildcard_id, regex_id} & scope["d2"])
    assert not ({wildcard_id, regex_id, text_id} & scope["h1"])
    assert text_id in scope["t1"] and not ({wildcard_id, regex_id} & scope["t1"])
    # 通配符尾星号允许附加文字；正则模式使用 fullmatch，附加文字的单元格不命中。
    misleading = [Unit("h", "xlsx_cell", "A1", "Employee ID 附加", {"sheet_id": "sheet:0", "row": 0, "col": 0}), Unit("d", "xlsx_cell", "A2", "EMP-111", {"sheet_id": "sheet:0", "row": 1, "col": 0})]
    misleading_scope = build_rule_scope_map(misleading, rules)
    assert wildcard_id in misleading_scope["d"]
    assert regex_id not in misleading_scope["d"]


def test_xlsx_header_scope_per_sheet_exports_and_survives_restart(tmp_path: Path):
    workbook = tmp_path / "多表员工名册_虚构.xlsx"
    _make_scoped_workbook(workbook)
    original_hash = hashlib.sha256(workbook.read_bytes()).hexdigest()
    data_dir = tmp_path / "data"
    client = _client(data_dir)
    try:
        pid = client.post("/api/projects", json={"name": "表头作用域验收（虚构）"}).json()["id"]
        with workbook.open("rb") as handle:
            imported = client.post(f"/api/projects/{pid}/records", files={"file": (workbook.name, handle)})
        assert imported.status_code == 201, imported.text
        assert imported.json()["hitCount"] == 0
        saved = client.put(f"/api/projects/{pid}/rules", json=_scope_rules())
        assert saved.status_code == 200, saved.text
        assert saved.json()["stats"]["hits"] == 10
        record_id = imported.json()["recordId"]
        detail = client.get(f"/api/projects/{pid}/records/{record_id}").json()
        hits = detail["hits"]
        assert sorted(h["value"] for h in hits if h["label"] == "emp_code") == ["EMP-101", "EMP-102", "EMP-202", "EMP-203"]
        # keyword 规则的命中值是关键词本身；“入口甲/乙/丙”各自贡献一次同值命中。
        assert sorted(h["value"] for h in hits if h["label"] == "entry_mark") == ["入口", "入口", "入口"]
        assert sorted(h["value"] for h in hits if h["label"] == "whole_col") == ["WH-003", "WH-004", "WH-005"]
        exported = client.post(f"/api/projects/{pid}/exports")
        assert exported.status_code == 201, exported.text
        exp = exported.json()
        out = Path(exp["redactedDirectory"]) / exp["files"][0]["relativePath"]
        wb = load_workbook(out, data_only=False)
        assert wb.sheetnames == ["名册", "分表"]
        a, b = wb["名册"], wb["分表"]
        # 表头及表头区保留；数据列按各自表头独立命中。
        assert a["A1"].value == "WH-001 标题"
        assert [a["A2"].value, a["B2"].value, a["C2"].value] == ["姓名", "员工编号", "备注"]
        assert a["B3"].value != "EMP-101" and a["B4"].value != "EMP-102"
        assert str(a["B3"].value).startswith("〈") and str(a["B4"].value).startswith("〈")
        c3 = str(a["C3"].value)
        assert c3.startswith("〈标记") and "甲" in c3 and "入口" not in c3 and "WH-003" not in c3
        assert b["B2"].value != "EMP-202" and b["B3"].value != "EMP-203"
        a3 = str(b["A3"].value)
        assert a3.startswith("〈标记") and "丙" in a3 and "入口" not in a3 and "WH-005" not in a3
        # 表头不误脱敏，未命中列的原值必须保留，证明作用域不是全局替换。
        assert a["C2"].value == "备注" and b["A1"].value == "备注"
        assert b["A2"].value == "WH-002 表头区"
        assert b["C2"].value == "WH-009"
        assert b["C3"].value == "EMP-303"
        assert b["A2"].value == "WH-002 表头区"
        assert hashlib.sha256(workbook.read_bytes()).hexdigest() == original_hash
    finally:
        client.__exit__(None, None, None)

    # 重启后 Unit.meta 仍从加密 Vault 恢复：修改表头规则可以重新构建出正确的列命中。
    persisted = VaultPersistence(data_dir)
    loaded = next(p for p in persisted.load_all() if p.id == pid)
    unit = next(u for u in loaded.records[record_id].extraction.units if u.label == "名册!B3")
    assert unit.meta["sheet_name"] == "名册" and unit.meta["row"] == 2 and unit.meta["col"] == 1
    reopened = _client(data_dir)
    try:
        changed = _scope_rules()
        changed["custom"][0]["header"]["pattern"] = "其他"
        result = reopened.put(f"/api/projects/{pid}/rules", json=changed)
        assert result.status_code == 200, result.text
        detail = reopened.get(f"/api/projects/{pid}/records/{record_id}").json()
        assert [h["value"] for h in detail["hits"] if h["label"] == "emp_code"] == ["EMP-303"]
        assert len([h for h in detail["hits"] if h["label"] == "whole_col"]) == 3
    finally:
        reopened.__exit__(None, None, None)


def test_docx_table_header_scope_only_changes_target_column(tmp_path: Path):
    source = tmp_path / "表格作用域_虚构.docx"
    doc = Document()
    doc.add_paragraph("正文 EMP-901 保持原样")
    table = doc.add_table(rows=3, cols=2)
    for cell, value in zip(table.rows[0].cells, ["姓名", "员工编号"]):
        cell.text = value
    table.cell(1, 0).text, table.cell(1, 1).text = "林虚构", "EMP-301"
    table.cell(2, 0).text, table.cell(2, 1).text = "周虚构", "EMP-302"
    doc.add_paragraph("结尾 EMP-902 保持原样")
    doc.save(source)
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    client = _client(tmp_path / "docx-data")
    try:
        pid = client.post("/api/projects", json={"name": "Word 表格作用域（虚构）"}).json()["id"]
        with source.open("rb") as handle:
            imported = client.post(f"/api/projects/{pid}/records", files={"file": (source.name, handle)})
        assert imported.status_code == 201, imported.text
        rules = normalize_rules({"custom": [_custom("docx_emp", "员工编号", "regex", r"EMP-[0-9]{3}", "docx_table", {"pattern": "员工编号", "matchType": "plainText", "searchRows": 1})]})
        saved = client.put(f"/api/projects/{pid}/rules", json=rules)
        assert saved.status_code == 200, saved.text
        detail = client.get(f"/api/projects/{pid}/records/{imported.json()['recordId']}").json()
        assert sorted(h["value"] for h in detail["hits"]) == ["EMP-301", "EMP-302"]
        # 坐标来自 Word 表格真实行列，正文段落不属于任何 table_id。
        units = VaultPersistence(tmp_path / "docx-data").load_all()[0].records[imported.json()["recordId"]].extraction.units
        header = next(u for u in units if u.text == "员工编号")
        assert header.meta["row"] == 0 and header.meta["col"] == 1 and header.meta.get("table_id")
        assert "table_id" not in next(u for u in units if "正文 EMP-901" in u.text).meta
        exported = client.post(f"/api/projects/{pid}/exports")
        assert exported.status_code == 201, exported.text
        exp = exported.json()
        out = Path(exp["redactedDirectory"]) / exp["files"][0]["relativePath"]
        redacted = Document(out)
        body = "\n".join(p.text for p in redacted.paragraphs)
        assert "EMP-901" in body and "EMP-902" in body
        out_table = redacted.tables[0]
        assert out_table.cell(0, 1).text == "员工编号"
        assert out_table.cell(1, 0).text == "林虚构" and out_table.cell(2, 0).text == "周虚构"
        assert out_table.cell(1, 1).text != "EMP-301" and out_table.cell(2, 1).text != "EMP-302"
        assert out_table.cell(1, 1).text.startswith("〈员工编号") and out_table.cell(2, 1).text.startswith("〈员工编号")
        assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash
    finally:
        client.__exit__(None, None, None)
