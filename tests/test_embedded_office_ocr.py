from __future__ import annotations

from io import BytesIO
from pathlib import Path
import zipfile

from docx import Document
from docx.shared import Inches
from fastapi.testclient import TestClient
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from PIL import Image as PILImage
import pytest

from offline_mask.engines.docx import DocxEngine
from offline_mask.engines.image import _OcrLine
from offline_mask.engines.pptx import PptxEngine
from offline_mask.engines.xlsx import XlsxEngine
from offline_mask.web.app import create_app


TOKEN = "embedded-office-ocr-session"
OCR_PHONE = "13900139000"
PPTX_FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_presentation.pptx"


def _blank_png() -> BytesIO:
    stream = BytesIO()
    PILImage.new("RGB", (320, 80), "white").save(stream, format="PNG")
    stream.seek(0)
    return stream


def _make_docx(path: Path) -> None:
    document = Document()
    document.add_paragraph("普通正文段落，无手机号。")
    document.add_picture(_blank_png(), width=Inches(2))
    document.save(path)


def _make_xlsx(path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = "普通单元格，无手机号。"
    sheet.add_image(XLImage(_blank_png()), "A4")
    workbook.save(path)


def _make_pptx(path: Path) -> None:
    # Keep the real PowerPoint-generated package structure, replacing its synthetic text with
    # neutral prose so the only sensitive hit in this test is the OCR result from the bitmap.
    replacements = {
        "星海计划": "普通项目", "林晓岚": "普通联系人", "13800138000": "00000000000",
        "lin.xiaolan@example.test": "无邮箱", "晨星科技": "普通单位",
    }
    with zipfile.ZipFile(PPTX_FIXTURE) as original, zipfile.ZipFile(path, "w") as target:
        for item in original.infolist():
            data = original.read(item.filename)
            if item.filename.endswith((".xml", ".rels")):
                text = data.decode("utf-8")
                for old, new in replacements.items():
                    text = text.replace(old, new)
                data = text.encode("utf-8")
            target.writestr(item, data)
        target.writestr("ppt/media/ocr-probe.png", _blank_png().getvalue())


@pytest.fixture
def fake_local_ocr(monkeypatch):
    import offline_mask.engines.image as image_engine

    monkeypatch.setattr(
        image_engine,
        "_ocr_lines",
        lambda _frame: [_OcrLine(f"联系电话：{OCR_PHONE}", 8, 12, 310, 56)],
    )


@pytest.mark.parametrize(
    ("extension", "factory", "engine_cls", "kind", "media_prefix"),
    [
        ("docx", _make_docx, DocxEngine, "docx_embedded_image_ocr", "word/media/"),
        ("xlsx", _make_xlsx, XlsxEngine, "xlsx_embedded_image_ocr", "xl/media/"),
        ("pptx", _make_pptx, PptxEngine, "pptx_embedded_image_ocr", "ppt/media/"),
    ],
)
def test_embedded_bitmap_ocr_is_reviewable_and_carrier_is_stripped(
    tmp_path: Path, fake_local_ocr, extension, factory, engine_cls, kind, media_prefix
):
    source = tmp_path / f"embedded.{extension}"
    factory(source)
    with zipfile.ZipFile(source) as archive:
        assert any(name.startswith(media_prefix) for name in archive.namelist())
    extracted = engine_cls().extract(source)
    ocr_units = [unit for unit in extracted.units if unit.kind == kind]
    assert len(ocr_units) == 1
    assert OCR_PHONE in ocr_units[0].text
    assert ocr_units[0].meta["removedOnExport"] is True
    assert extracted.coverage["imageOcr"] is True
    assert extracted.coverage["imageOcrUnits"] == 1
    assert any("本地 OCR" in warning and "移除全部媒体" in warning for warning in extracted.warnings)
    assert any("内嵌图片" in unit.label and "OCR" in unit.label for unit in ocr_units)


@pytest.mark.parametrize(
    ("extension", "factory", "engine_cls", "kind", "media_prefix"),
    [
        ("docx", _make_docx, DocxEngine, "docx_embedded_image_ocr", "word/media/"),
        ("xlsx", _make_xlsx, XlsxEngine, "xlsx_embedded_image_ocr", "xl/media/"),
        ("pptx", _make_pptx, PptxEngine, "pptx_embedded_image_ocr", "ppt/media/"),
    ],
)
def test_embedded_ocr_hit_export_does_not_leak_or_register_unused_alias(
    tmp_path: Path, fake_local_ocr, extension, factory, engine_cls, kind, media_prefix
):
    source = tmp_path / f"source.{extension}"
    factory(source)
    app = create_app(tmp_path / "data", session_token=TOKEN)
    with TestClient(app) as client:
        assert client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
        created = client.post("/api/projects", json={"name": "内嵌位图OCR验收（虚构）", "keywords": []})
        assert created.status_code == 201
        project_id = created.json()["id"]
        with source.open("rb") as handle:
            upload = client.post(
                f"/api/projects/{project_id}/records",
                files={"file": (f"位图样例.{extension}", handle)},
                data={"relativePath": f"位图样例.{extension}"},
            )
        assert upload.status_code == 201, upload.text
        payload = upload.json()
        assert payload["format"] == extension
        assert any("本地 OCR" in warning for warning in payload["warnings"])
        project = client.get(f"/api/projects/{project_id}").json()
        assert project["stats"]["hits"] == 1
        record = project["records"][0]
        detail = client.get(f"/api/projects/{project_id}/records/{record['recordId']}")
        assert detail.status_code == 200, detail.text
        ocr_unit_ids = {
            unit.id for unit in engine_cls().extract(source).units if unit.kind == kind
        }
        ocr_hits = [hit for hit in detail.json()["hits"] if hit["unitId"] in ocr_unit_ids]
        assert len(ocr_hits) == 1 and OCR_PHONE in ocr_hits[0]["value"]

        exported = client.post(f"/api/projects/{project_id}/exports")
        assert exported.status_code == 201, exported.text
        info = exported.json()
        export_id = info["exportId"]
        entry = info["files"][0]
        download = client.get(f"/api/projects/{project_id}/exports/{export_id}/files/{entry['recordId']}")
        assert download.status_code == 200
        saved = tmp_path / f"server-download.{extension}"
        saved.write_bytes(download.content)
        with zipfile.ZipFile(saved) as archive:
            names = archive.namelist()
            assert not any(name.startswith(media_prefix) for name in names)
            package_text = b"\n".join(
                archive.read(name) for name in names if name.endswith((".xml", ".rels"))
            ).decode("utf-8", errors="ignore")
            assert OCR_PHONE not in package_text
        final_extraction = engine_cls().extract(saved)
        assert all(unit.kind != kind for unit in final_extraction.units)
        if extension == "docx":
            assert [unit.kind for unit in final_extraction.units] == ["docx_paragraph"]
        elif extension == "xlsx":
            assert [unit.kind for unit in final_extraction.units] == ["xlsx_cell"]
        else:
            assert final_extraction.units and all(unit.kind == "slideParagraph" for unit in final_extraction.units)
        mapping = client.get(f"/api/projects/{project_id}/exports/{export_id}/mapping")
        assert mapping.status_code == 200
        # The stripped bitmap leaves no original in the export or mapping; mapping stores only the
        # opaque originalRef and an alias that can still be restored if external text happens to use it.
        assert OCR_PHONE not in mapping.text
        assert not any(
            OCR_PHONE in str(entry.get("alias", "")) or OCR_PHONE in str(entry.get("original", ""))
            for entry in mapping.json().get("entities", [])
        )
        restored = client.post(
            f"/api/projects/{project_id}/restore",
            json={"exportId": export_id, "text": f"外部文本残留 〈手机号1〉 与原文 {OCR_PHONE}"},
        )
        assert restored.status_code == 200, restored.text
        assert restored.json()["text"] == f"外部文本残留 {OCR_PHONE} 与原文 {OCR_PHONE}"
