from __future__ import annotations

import hashlib
import io
import json
import warnings
from pathlib import Path

import fitz
import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from offline_mask.domain.policy import detect_text
from offline_mask.engines import DocxEngine, EngineError, PdfEngine
from offline_mask.web.app import create_app
from scripts.generate_demo import FAKE_ID, build_docx, build_pdf, build_xlsx


TOKEN = "pytest-local-session-token"


@pytest.fixture
def client(tmp_path: Path):
    app = create_app(tmp_path, session_token=TOKEN)
    with TestClient(app) as test_client:
        response = test_client.post("/api/session", headers={"x-session-token": TOKEN})
        assert response.status_code == 200
        assert response.json()["ok"] is True
        yield test_client


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _upload(client: TestClient, project_id: str, path: Path, relative_path: str | None = None):
    with path.open("rb") as handle:
        return client.post(
            f"/api/projects/{project_id}/records",
            files={"file": (path.name, handle)},
            data={"relativePath": relative_path or path.name},
        )


def test_builtin_rules_and_custom_keywords_with_checksum_negatives():
    keywords = ["星海计划", "A+B[机密]"]
    text = (
        "手机 13800138000；身份证 11010519491231002X；"
        "邮箱 lin.xiaolan@example.test；银行卡 6222021234567894；"
        "项目星海计划，临时代号 A+B[机密]。"
    )
    hits = detect_text(text, "u0001", keywords)
    found = {text[hit.start : hit.end]: hit.label for hit in hits}
    assert found == {
        "13800138000": "phone",
        "11010519491231002X": "id_card",
        "lin.xiaolan@example.test": "email",
        "6222021234567894": "bank_card",
        "星海计划": "custom_keyword",
        "A+B[机密]": "custom_keyword",
    }
    assert all(0 <= hit.start < hit.end <= len(text) for hit in hits)
    assert len({(hit.start, hit.end) for hit in hits}) == len(hits)

    negatives = (
        "手机 12345678901；身份证 110105194912310021；"
        "银行卡 6222021234567895；普通项目；not-an-email。"
    )
    negative_hits = detect_text(negatives, "u0002", ["普通项目"])
    assert [(negatives[hit.start : hit.end], hit.label) for hit in negative_hits] == [
        ("普通项目", "custom_keyword")
    ]


def test_docx_xlsx_pdf_full_workflow(client: TestClient, tmp_path: Path):
    warnings.filterwarnings("ignore", category=FutureWarning)
    samples = tmp_path / "samples"
    samples.mkdir()
    docx_path = build_docx(samples / "员工入职与薪酬核对表_虚构.docx")
    xlsx_path = build_xlsx(samples / "供应商结算清单_虚构.xlsx")
    pdf_path = build_pdf(samples / "contact_smoke_虚构.pdf")
    before = {path.name: _sha256(path) for path in (docx_path, xlsx_path, pdf_path)}

    created = client.post(
        "/api/projects",
        json={"name": "P0 离线验证（虚构）", "keywords": ["星海计划", "晨星科技"]},
    )
    assert created.status_code == 201
    project = created.json()
    project_id = project["id"]
    assert project["keywords"] == ["星海计划", "晨星科技"]

    records: dict[str, str] = {}
    notices: list[str] = []
    for path in (docx_path, xlsx_path, pdf_path):
        response = _upload(client, project_id, path, f"虚构资料/{path.name}")
        assert response.status_code == 201, response.text
        payload = response.json()
        assert payload["duplicate"] is False
        assert payload["format"] == path.suffix[1:]
        records[path.suffix] = payload["recordId"]
        notices.extend(payload["warnings"])
    assert any("元数据" in notice for notice in notices)
    assert any("隐藏工作表" in notice for notice in notices)

    duplicate = _upload(client, project_id, docx_path, "重复导入/员工入职与薪酬核对表_虚构.docx")
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True
    assert duplicate.json()["recordId"] == records[".docx"]
    assert client.get(f"/api/projects/{project_id}").json()["stats"]["files"] == 3

    unsupported = tmp_path / "unsupported.bin"
    unsupported.write_bytes(b"\x00\x01\x02\x03")
    assert _upload(client, project_id, unsupported).status_code == 415

    project = client.get(f"/api/projects/{project_id}").json()
    assert project["stats"]["hits"] == 41
    record_by_suffix = {record["format"]: record for record in project["records"]}
    assert {record["format"]: record["hitCount"] for record in record_by_suffix.values()} == {
        "docx": 18,
        "xlsx": 17,
        "pdf": 6,
    }
    assert all(record["relativePath"].startswith("虚构资料/") for record in record_by_suffix.values())

    # 人工取消一个重复出现的手机号：只保留这一处，其他出现位置继续脱敏。
    docx_detail = client.get(f"/api/projects/{project_id}/records/{records['.docx']}").json()
    phone_hits = [hit for hit in docx_detail["hits"] if hit["value"] == "13800138000"]
    assert len(phone_hits) == 4
    rejected_phone = phone_hits[0]
    toggled = client.patch(
        f"/api/projects/{project_id}/hits/{rejected_phone['id']}", json={"accepted": False}
    )
    assert toggled.status_code == 200
    assert toggled.json()["stats"]["rejected"] == 1

    xlsx_detail = client.get(f"/api/projects/{project_id}/records/{records['.xlsx']}").json()
    xlsx_phone_hits = [hit for hit in xlsx_detail["hits"] if hit["value"] == "13800138000"]
    assert len(xlsx_phone_hits) == 3
    assert client.patch(
        f"/api/projects/{project_id}/hits/{xlsx_phone_hits[0]['id']}", json={"accepted": False}
    ).status_code == 200

    # 整项取消：PDF 的紧凑银行卡号只有一个命中，不应进入本次导出的映射。
    pdf_detail = client.get(f"/api/projects/{project_id}/records/{records['.pdf']}").json()
    rejected_bank = next(hit for hit in pdf_detail["hits"] if hit["value"] == "6222021234567894")
    assert client.patch(
        f"/api/projects/{project_id}/hits/{rejected_bank['id']}", json={"accepted": False}
    ).status_code == 200

    # 手动补标：选择一段规则没有识别到的虚构姓名。
    manual_unit = next(
        unit for unit in docx_detail["units"] if unit["text"].startswith("联系人：林晓岚（虚构）")
    )
    manual_start = manual_unit["text"].index("林晓岚")
    manual_response = client.post(
        f"/api/projects/{project_id}/records/{records['.docx']}/hits/manual",
        json={
            "unitId": manual_unit["id"],
            "start": manual_start,
            "end": manual_start + len("林晓岚"),
            "alias": "〈员工甲〉",
        },
    )
    assert manual_response.status_code == 201, manual_response.text
    manual_hit = next(
        hit for hit in manual_response.json()["hits"] if hit["manual"] and hit["value"] == "林晓岚"
    )
    assert manual_hit["source"] == "manual"
    assert manual_hit["alias"] == "〈员工甲〉"
    assert manual_hit["accepted"] is True

    # 同一姓名在表格中也有一处；把两处都补标后，导出校验才能确认没有同名残留。
    table_name_unit = next(
        unit for unit in manual_response.json()["units"] if unit["text"] == "林晓岚"
    )
    second_manual = client.post(
        f"/api/projects/{project_id}/records/{records['.docx']}/hits/manual",
        json={
            "unitId": table_name_unit["id"],
            "start": 0,
            "end": len("林晓岚"),
            "alias": "〈员工甲〉",
        },
    )
    assert second_manual.status_code == 201, second_manual.text
    manual_hits = [hit for hit in second_manual.json()["hits"] if hit["manual"]]
    assert len(manual_hits) == 2
    assert {hit["alias"] for hit in manual_hits} == {"〈员工甲〉"}

    # 调整替换文本：同一实体的全部已接受出现位置都使用新代号。
    phone_entity = next(
        entity for entity in toggled.json()["entities"] if entity["original"] == "13800138000"
    )
    renamed = client.put(
        f"/api/projects/{project_id}/entities/{phone_entity['entityId']}/alias",
        json={"alias": "〈联系电话甲〉"},
    )
    assert renamed.status_code == 200
    renamed_project = renamed.json()
    phone_entity = next(
        entity for entity in renamed_project["entities"] if entity["entityId"] == phone_entity["entityId"]
    )
    assert phone_entity["alias"] == "〈联系电话甲〉"
    assert phone_entity["fixed"] is True
    # 替换文本不能泄漏原始值，也不能被其他实体占用。
    assert client.put(
        f"/api/projects/{project_id}/entities/{phone_entity['entityId']}/alias",
        json={"alias": "13800138000"},
    ).status_code == 422
    other_entity = next(entity for entity in renamed_project["entities"] if entity["label"] == "email")
    assert client.put(
        f"/api/projects/{project_id}/entities/{other_entity['entityId']}/alias",
        json={"alias": "〈联系电话甲〉"},
    ).status_code == 409

    export_response = client.post(f"/api/projects/{project_id}/exports")
    assert export_response.status_code == 201, export_response.text
    exported = export_response.json()
    export_id = exported["exportId"]
    exported_project = exported["project"]
    assert exported_project["stats"] == {
        "files": 3,
        "hits": 43,
        "accepted": 40,
        "rejected": 3,
        "manual": 2,
    }
    assert len(exported["files"]) == 3
    assert any("人工保留了 1 处命中未脱敏" in notice for notice in exported["warnings"])
    assert sum("人工保留了" in notice for notice in exported["warnings"]) == 3
    assert all("虚构资料" in entry["relativePath"] for entry in exported["files"])

    redacted_dir = Path(exported["redactedDirectory"]).resolve()
    mapping_path = Path(exported["mappingPath"]).resolve()
    manifest_path = Path(exported["manifestPath"]).resolve()
    assert mapping_path.parent.name == "_private"
    assert mapping_path.is_relative_to(Path(exported["directory"]).resolve())
    assert not mapping_path.is_relative_to(redacted_dir)
    assert manifest_path.parent == mapping_path.parent
    assert mapping_path.is_file() and manifest_path.is_file()

    mapping_response = client.get(f"/api/projects/{project_id}/exports/{export_id}/mapping")
    assert mapping_response.status_code == 200
    assert mapping_response.headers["cache-control"] == "no-store"
    assert f'alias-map-{export_id}.json' in mapping_response.headers["content-disposition"]
    mapping = mapping_response.json()
    assert mapping == json.loads(mapping_path.read_text(encoding="utf-8"))
    assert mapping["schema"] == "lm.alias-map/1"
    assert mapping["projectId"] == project_id
    mapping_text = mapping_response.text
    mapped_ids = {item["entityId"] for item in mapping["entities"]}
    entities_by_original = {entity["original"]: entity for entity in exported_project["entities"]}
    rejected_bank_alias = entities_by_original["6222021234567894"]["alias"]
    assert rejected_bank_alias.startswith("〈银行卡号")
    assert entities_by_original["6222021234567894"]["entityId"] not in mapped_ids
    assert entities_by_original["林晓岚"]["entityId"] in mapped_ids
    assert entities_by_original["13800138000"]["alias"] == "〈联系电话甲〉"
    assert next(
        item for item in mapping["entities"]
        if item["entityId"] == entities_by_original["13800138000"]["entityId"]
    )["mainAlias"] == "〈联系电话甲〉"
    for secret in ("13800138000", "林晓岚", "11010519491231002X", "lin.xiaolan@example.test"):
        assert secret not in mapping_text
    for item in mapping["entities"]:
        assert item["originalRef"].startswith(f"vault://project/{project_id}/entities/")
        assert item["subjectKey"].startswith("hmac-sha256:base64url:")
        assert "original" not in item

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["verified"] is True
    manifest_files = {item["recordId"]: item for item in manifest["files"]}
    downloaded: dict[str, Path] = {}
    for entry in exported["files"]:
        suffix = Path(entry["relativePath"]).suffix
        response = client.get(
            f"/api/projects/{project_id}/exports/{export_id}/files/{entry['recordId']}"
        )
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        output = tmp_path / f"downloaded{suffix}"
        output.write_bytes(response.content)
        downloaded[suffix] = output
        assert response.content == (redacted_dir / entry["relativePath"]).read_bytes()
        assert len(response.content) == entry["size"] == manifest_files[entry["recordId"]]["size"]
        assert hashlib.sha256(response.content).hexdigest() == entry["sha256"]
        assert manifest_files[entry["recordId"]]["sha256"] == entry["sha256"]

    # DOCX：独立读取正文/表格/页眉页脚，验证接受项替换、拒绝项保留、人工补标生效。
    docx_output = downloaded[".docx"]
    document = Document(docx_output)
    docx_parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            docx_parts.extend(cell.text for cell in row.cells)
    for section in document.sections:
        docx_parts.extend(paragraph.text for paragraph in section.header.paragraphs)
        docx_parts.extend(paragraph.text for paragraph in section.footer.paragraphs)
    docx_text = "\n".join(docx_parts)
    assert docx_text.count("13800138000") == 1
    assert docx_text.count("〈联系电话甲〉") == 3
    assert "〈手机号1〉" not in docx_text
    assert "〈员工甲〉" in docx_text
    assert "联系人：〈员工甲〉（虚构）" in docx_text
    assert docx_text.count("〈员工甲〉") == 2
    assert "林晓岚" not in docx_text
    for secret in (
        "13900139000",
        "11010519491231002X",
        "lin.xiaolan@example.test",
        "zhou.mingyuan@example.test",
        "星海计划",
        "晨星科技",
        "6222 0212 3456 7894",
        "4111 1111 1111 1111",
    ):
        assert secret not in docx_text
    assert not document.core_properties.author
    DocxEngine().extract(docx_output)  # 导出包应能被本机引擎重新打开。

    # XLSX：独立读取所有工作表（含隐藏表）的单元格。
    xlsx_output = downloaded[".xlsx"]
    workbook = load_workbook(xlsx_output, data_only=False)
    assert workbook.sheetnames == ["供应商结算清单", "隐藏核对表"]
    assert workbook["隐藏核对表"].sheet_state == "hidden"
    xlsx_texts: list[str] = []
    for worksheet in workbook.worksheets:
        for row in worksheet.iter_rows():
            for cell in row:
                if cell.value is not None:
                    xlsx_texts.append(str(cell.value))
    xlsx_text = "\n".join(xlsx_texts)
    assert xlsx_text.count("13800138000") == 1
    assert xlsx_text.count("〈联系电话甲〉") == 2
    assert workbook["隐藏核对表"]["B3"].value == "〈联系电话甲〉"
    for secret in (
        "13900139000",
        "11010519491231002X",
        "lin.xiaolan@example.test",
        "zhou.mingyuan@example.test",
        "星海计划",
        "晨星科技",
        "6222 0212 3456 7894",
        "4111 1111 1111 1111",
    ):
        assert secret not in xlsx_text
    workbook.close()

    # PDF：被接受的命中原文消失、整项取消的银行卡保留；元数据/附件被清空。
    pdf_output = downloaded[".pdf"]
    with fitz.open(pdf_output) as pdf:
        pdf_text = "\n".join(page.get_text("text") for page in pdf)
        assert pdf.embfile_count() == 0
        metadata = pdf.metadata or {}
        for key in (
            "title", "author", "subject", "keywords", "creator", "producer",
            "creationDate", "modDate", "trapped",
        ):
            assert not metadata.get(key)
        assert not pdf.get_xml_metadata().strip()
        assert pdf.page_count == 1
    assert pdf_text.count("13800138000") == 0
    assert "13900139000" not in pdf_text
    assert "11010519491231002X" not in pdf_text
    assert "lin.xiaolan@example.test" not in pdf_text
    assert "4111111111111111" not in pdf_text
    assert pdf_text.count("6222021234567894") == 1  # 用户明确取消的那一个命中。
    assert "〈联系电话甲〉" in pdf_text
    assert rejected_bank_alias not in pdf_text

    # 原始样本只读：导入/导出前后哈希不变。
    for path in (docx_path, xlsx_path, pdf_path):
        assert _sha256(path) == before[path.name]

    # 用外部 AI 风格的文本验证代号还原；未映射文本保持不变。
    phone_alias = "〈联系电话甲〉"
    email_alias = entities_by_original["lin.xiaolan@example.test"]["alias"]
    external_ai_text = (
        f"外部 AI 回复：请〈员工甲〉核对。联系人电话 {phone_alias}，"
        f"邮箱 {email_alias}；再次联系 {phone_alias}。"
        f"旧代号 〈手机号1〉、已拒绝的 {rejected_bank_alias} 和普通文字保持不变。"
    )
    restored_response = client.post(
        f"/api/projects/{project_id}/restore",
        json={"text": external_ai_text, "exportId": export_id},
    )
    assert restored_response.status_code == 200, restored_response.text
    restored = restored_response.json()
    assert restored["exportId"] == export_id
    assert restored["replaced"] == 4
    assert restored["usedAliases"] == 3
    assert "请林晓岚核对" in restored["text"]
    assert f"联系人电话 13800138000，邮箱 lin.xiaolan@example.test；再次联系 13800138000。" in restored["text"]
    assert f"旧代号 〈手机号1〉、已拒绝的 {rejected_bank_alias} 和普通文字保持不变。" in restored["text"]

    latest_restore = client.post(
        f"/api/projects/{project_id}/restore", json={"text": f"最新一次导出仍可还原 {email_alias}。"}
    )
    assert latest_restore.status_code == 200
    assert latest_restore.json()["text"] == "最新一次导出仍可还原 lin.xiaolan@example.test。"


def test_selective_rejection_and_integrity_guard_on_repeated_pdf_value(client: TestClient, tmp_path: Path):
    source = tmp_path / "repeated_phone_fictional.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page(width=420, height=220)
        page.insert_text((36, 60), "FICTIONAL DEMO - NOT REAL DATA", fontsize=11, fontname="helv")
        page.insert_text((36, 100), "Primary mobile: 13800138000", fontsize=11, fontname="helv")
        page.insert_text((36, 132), "Repeated mobile: 13800138000", fontsize=11, fontname="helv")
        pdf.save(source)

    project_id = client.post(
        "/api/projects", json={"name": "PDF 局部审阅验证", "keywords": []}
    ).json()["id"]
    uploaded = _upload(client, project_id, source)
    assert uploaded.status_code == 201, uploaded.text
    record_id = uploaded.json()["recordId"]
    detail = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
    phone_hits = [hit for hit in detail["hits"] if hit["value"] == "13800138000"]
    assert len(phone_hits) == 2
    assert client.patch(
        f"/api/projects/{project_id}/hits/{phone_hits[0]['id']}", json={"accepted": False}
    ).status_code == 200

    exported_response = client.post(f"/api/projects/{project_id}/exports")
    assert exported_response.status_code == 201, exported_response.text
    exported = exported_response.json()
    assert any("人工保留了 1 处命中未脱敏" in notice for notice in exported["warnings"])
    output_path = tmp_path / "repeated_redacted.pdf"
    download = client.get(
        f"/api/projects/{project_id}/exports/{exported['exportId']}/files/{record_id}"
    )
    assert download.status_code == 200
    output_path.write_bytes(download.content)
    extracted = PdfEngine().extract(output_path)
    output_text = "\n".join(unit.text for unit in extracted.units)
    assert output_text.count("13800138000") == 1
    assert output_text.count("〈手机号1〉") == 1

    # 如果保留数量与审阅决定不一致，独立校验必须失败，不能静默发布为已验证。
    with pytest.raises(EngineError, match="数量与审阅决定不一致"):
        PdfEngine().verify(
            source, output_path, originals=[], allowed_originals={"13800138000": 2}
        )
    restored = client.post(
        f"/api/projects/{project_id}/restore", json={"text": "请回拨〈手机号1〉。"}
    )
    assert restored.status_code == 200
    assert restored.json()["text"] == "请回拨13800138000。"


def test_restore_requires_an_export_and_session_is_required(tmp_path: Path):
    app = create_app(tmp_path, session_token=TOKEN)
    with TestClient(app) as anonymous:
        assert anonymous.get("/api/projects").status_code == 401
        assert anonymous.post("/api/session", headers={"x-session-token": "wrong"}).status_code == 401
    with TestClient(app) as client:
        assert client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
        project_id = client.post("/api/projects", json={"name": "尚未导出"}).json()["id"]
        response = client.post(f"/api/projects/{project_id}/restore", json={"text": "〈手机号1〉"})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "NO_EXPORT"
        empty_export = client.post(f"/api/projects/{project_id}/exports")
        assert empty_export.status_code == 409
        assert client.get("/api/health").json()["mode"] == "offline"


def test_manual_mark_partial_repeated_value_and_selective_reject_export(
    client: TestClient, tmp_path: Path
):
    """Regression: an explicitly marked occurrence may share its text with unmarked cells.

    The export verifier must still accept the exact redacted plan: one manually
    marked 林晓岚 becomes an alias while the unmarked second occurrence stays as
    original text; one rejected phone position stays original while the other two
    are replaced. Whole-package zero-occurrence checks are only for values that
    are absent from the approved expected visible text.
    """
    xlsx_path = build_xlsx(tmp_path / "供应商结算清单_虚构.xlsx")
    project_id = client.post(
        "/api/projects", json={"name": "部分保留回归（虚构）", "keywords": ["星海计划"]}
    ).json()["id"]
    uploaded = _upload(client, project_id, xlsx_path)
    assert uploaded.status_code == 201, uploaded.text
    record_id = uploaded.json()["recordId"]
    detail = client.get(f"/api/projects/{project_id}/records/{record_id}").json()

    phone_hits = [hit for hit in detail["hits"] if hit["value"] == "13800138000"]
    assert len(phone_hits) == 3
    rejected = client.patch(
        f"/api/projects/{project_id}/hits/{phone_hits[0]['id']}", json={"accepted": False}
    )
    assert rejected.status_code == 200

    name_unit = next(unit for unit in detail["units"] if unit["text"] == "林晓岚")
    manual = client.post(
        f"/api/projects/{project_id}/records/{record_id}/hits/manual",
        json={"unitId": name_unit["id"], "start": 0, "end": 3, "alias": "〈联系人甲〉"},
    )
    assert manual.status_code == 201, manual.text

    exported_response = client.post(f"/api/projects/{project_id}/exports")
    assert exported_response.status_code == 201, exported_response.text
    exported = exported_response.json()
    assert any("人工保留了 1 处命中未脱敏" in notice for notice in exported["warnings"])
    # One keyword + two phones + two emails + two cards + one ID + one manual entity.
    assert exported["entityCount"] == 9
    redacted = client.get(
        f"/api/projects/{project_id}/exports/{exported['exportId']}/files/{record_id}"
    )
    assert redacted.status_code == 200
    workbook = load_workbook(io.BytesIO(redacted.content), data_only=False)
    cells = [
        value
        for sheet in workbook.worksheets
        for row in sheet.iter_rows(values_only=True)
        for value in row
        if isinstance(value, str)
    ]
    assert sum(text.count("林晓岚") for text in cells) == 1
    assert sum(text.count("〈联系人甲〉") for text in cells) == 1
    assert sum(text.count("13800138000") for text in cells) == 1
    assert sum(text.count("〈手机号1〉") for text in cells) == 2
    assert all("星海计划" not in text for text in cells)
    assert workbook["隐藏核对表"].sheet_state == "hidden"
