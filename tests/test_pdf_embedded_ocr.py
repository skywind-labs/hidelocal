"""混合版式 PDF：对带文本层页面中的截图/插图做本地 OCR 并物理重绘图片像素。"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from offline_mask.engines.base import EngineError, RedactionEdit
from offline_mask.engines.image import _ocr_lines
from offline_mask.engines.pdf import PdfEngine, _rapidocr_engine
from offline_mask.web.app import create_app

_FONT_PATH = Path("C:/Windows/Fonts/msyh.ttc")


def _font() -> ImageFont.FreeTypeFont:
    if not _FONT_PATH.is_file():
        pytest.skip("本机缺少可渲染中文的字体，嵌入图片 OCR 夹具跳过")
    return ImageFont.truetype(str(_FONT_PATH), 44)


def _screenshot(path: Path, phone: str = "13900139000") -> None:
    font = _font()
    image = Image.new("RGB", (900, 220), "white")
    draw = ImageDraw.Draw(image)
    draw.text((30, 30), f"联系电话：{phone}", font=font, fill="black")
    draw.text((30, 120), "邮箱：zhou.mingyuan@example.test", font=font, fill="black")
    image.save(path)


def _bitmap_from_pdf(path: Path, page_index: int = 0) -> Image.Image:
    doc = fitz.open(path)
    try:
        info = doc.load_page(page_index).get_images(full=True)[0]
        pix = fitz.Pixmap(doc, info[0])
        return Image.open(BytesIO(pix.tobytes("png"))).convert("RGB")
    finally:
        doc.close()


def _compact_ocr(image: Image.Image) -> str:
    return "".join("".join(line.text for line in _ocr_lines(image)).split())


def test_mixed_page_image_ocr_is_physical_and_native_text_remains_selectable(tmp_path: Path):
    if _rapidocr_engine() is None:
        pytest.skip("本机未启用 RapidOCR")
    shot = tmp_path / "截图.png"
    _screenshot(shot)
    source = tmp_path / "mix.pdf"
    doc = fitz.open()
    try:
        page = doc.new_page(width=900, height=300)
        page.insert_text((30, 28), "Native text layer 13800138000")
        page.insert_image(fitz.Rect(20, 45, 880, 250), filename=str(shot))
        doc.save(source)
    finally:
        doc.close()

    engine = PdfEngine()
    extracted = engine.extract(source)
    # 负控：未脱敏原件的嵌入位图必须被 OCR 复检识别为残留，证明校验不是空跑。
    with pytest.raises(EngineError, match="内嵌图片像素校验未通过"):
        engine.verify(source, source, originals=["13900139000"])
    assert extracted.coverage["embeddedOcrImages"] == 1
    assert extracted.coverage["imageOcr"] is True
    assert len(extracted.units) == 2
    image_unit = next(unit for unit in extracted.units if unit.id.startswith("img-x"))
    native_unit = next(unit for unit in extracted.units if unit.id.startswith("u0"))
    assert image_unit.kind == "pdf_embedded_image_text"
    assert "13900139000" in image_unit.text and "zhou.mingyuan@example.test" in image_unit.text
    assert native_unit.text.strip() == "Native text layer 13800138000"

    start = image_unit.text.index("13900139000")
    edits = {image_unit.id: [RedactionEdit(start, start + len("13900139000"), "手机号1")]}
    output = tmp_path / "mix.redacted.pdf"
    engine.render(source, output, edits_by_unit=edits)
    # 走生产导出相同的引擎校验：文本层、扫描页 OCR 与 PDF 底层解压流三层残留检查。
    engine.verify(source, output, originals=["13900139000"])

    out_doc = fitz.open(output)
    try:
        # 仅改写选中的嵌入图片；页面上另外一处未选中的原生文字及其文本层保持可用。
        assert "Native text layer 13800138000" in out_doc[0].get_text()
        assert len(out_doc[0].get_images(full=True)) == 1
    finally:
        out_doc.close()
    redacted = _bitmap_from_pdf(output)
    ocr = _compact_ocr(redacted)
    assert "13900139000" not in ocr
    assert "手机号" in ocr  # 代号实际烧录进替换后的像素，而非仅白块
    assert "zhou.mingyuan@example.test" in ocr  # 未选中的其他敏感文字仍是负控


def test_shared_image_xobject_is_one_unit_and_replaced_on_every_page(tmp_path: Path):
    if _rapidocr_engine() is None:
        pytest.skip("本机未启用 RapidOCR")
    shot = tmp_path / "共用截图.png"
    _screenshot(shot, "13900139000")
    source = tmp_path / "shared.pdf"
    doc = fitz.open()
    try:
        for label in ("First native page", "Second native page"):
            page = doc.new_page(width=900, height=300)
            page.insert_text((30, 28), label)
            page.insert_image(fitz.Rect(20, 45, 880, 250), filename=str(shot))
        doc.save(source)
    finally:
        doc.close()

    engine = PdfEngine()
    extracted = engine.extract(source)
    image_units = [unit for unit in extracted.units if unit.kind == "pdf_embedded_image_text"]
    assert len(image_units) == 1, "同一 XObject 跨页复用只展示一个命中单元"
    assert extracted.coverage["embeddedOcrImages"] == 1
    unit = image_units[0]
    start = unit.text.index("13900139000")
    output = tmp_path / "shared.redacted.pdf"
    engine.render(source, output, edits_by_unit={unit.id: [RedactionEdit(start, start + 11, "手机号1")]})

    check = fitz.open(output)
    try:
        assert check.page_count == 2
        assert check[0].get_images(full=True)[0][0] == check[1].get_images(full=True)[0][0]
        assert "Second native page" in check[1].get_text()
    finally:
        check.close()
    for page_index in (0, 1):
        compact = _compact_ocr(_bitmap_from_pdf(output, page_index))
        assert "13900139000" not in compact
        assert "手机号" in compact
        assert "zhou.mingyuan@example.test" in compact


def test_embedded_image_ocr_runs_through_api_export_mapping_and_restore(tmp_path: Path):
    if _rapidocr_engine() is None:
        pytest.skip("本机未启用 RapidOCR")
    shot = tmp_path / "应收对账截图.png"
    _screenshot(shot)
    source = tmp_path / "混合版式对账资料（虚构）.pdf"
    doc = fitz.open()
    try:
        page = doc.new_page(width=900, height=300)
        page.insert_text((30, 28), "Native contact 13800138000")
        page.insert_image(fitz.Rect(20, 45, 880, 250), filename=str(shot))
        doc.save(source)
    finally:
        doc.close()

    token = "pytest-embedded-ocr-session"
    data_dir = tmp_path / "api-data"
    data_dir.mkdir()
    with TestClient(create_app(data_dir, session_token=token)) as client:
        assert client.post("/api/session", headers={"x-session-token": token}).status_code == 200
        created = client.post("/api/projects", json={"name": "内嵌图片端到端（虚构）", "keywords": []})
        assert created.status_code == 201
        project_id = created.json()["id"]
        with source.open("rb") as handle:
            imported = client.post(
                f"/api/projects/{project_id}/records",
                files={"file": (source.name, handle)},
                data={"relativePath": source.name},
            )
        assert imported.status_code == 201, imported.text
        payload = imported.json()
        assert any("内嵌图片" in warning for warning in payload["warnings"])
        detail = client.get(f"/api/projects/{project_id}/records/{payload['recordId']}").json()
        hits_by_value = {hit["value"]: hit for hit in detail["hits"]}
        assert set(hits_by_value) == {"13800138000", "13900139000", "zhou.mingyuan@example.test"}
        assert hits_by_value["13900139000"]["unitId"].startswith("img-x")

        exported_response = client.post(f"/api/projects/{project_id}/exports")
        assert exported_response.status_code == 201, exported_response.text
        exported = exported_response.json()
        export_id = exported["exportId"]
        assert exported["project"]["stats"]["accepted"] == 3
        entry = exported["files"][0]
        download = client.get(f"/api/projects/{project_id}/exports/{export_id}/files/{entry['recordId']}")
        assert download.status_code == 200
        output = tmp_path / "api-downloaded.pdf"
        output.write_bytes(download.content)
        engine = PdfEngine()
        engine.verify(
            source,
            output,
            originals=["13800138000", "13900139000", "zhou.mingyuan@example.test"],
        )
        bitmap = _bitmap_from_pdf(output)
        bitmap_compact = _compact_ocr(bitmap)
        assert "13900139000" not in bitmap_compact
        assert "zhou.mingyuan@example.test" not in bitmap_compact
        assert "Native contact 13800138000" not in fitz.open(output)[0].get_text()

        mapping = client.get(f"/api/projects/{project_id}/exports/{export_id}/mapping")
        assert mapping.status_code == 200
        assert all(value not in mapping.text for value in ("13800138000", "13900139000", "zhou.mingyuan@example.test"))
        aliases = {
            entity["original"]: entity["alias"]
            for entity in exported["project"]["entities"]
            if entity["entityId"] in {item["entityId"] for item in mapping.json()["entities"]}
        }
        ai_reply = f"请回拨 {aliases['13900139000']}，邮箱 {aliases['zhou.mingyuan@example.test']}。"
        restored_response = client.post(
            f"/api/projects/{project_id}/restore",
            json={"text": ai_reply, "exportId": export_id},
        )
        assert restored_response.status_code == 200, restored_response.text
        assert restored_response.json()["text"] == "请回拨 13900139000，邮箱 zhou.mingyuan@example.test。"
