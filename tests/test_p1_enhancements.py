from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient

from offline_mask.engines import EngineError, PdfEngine
from offline_mask.web.app import create_app
from scripts.generate_demo import build_docx


TOKEN = "pytest-p1-session-token"


@pytest.fixture
def client(tmp_path: Path):
    app = create_app(tmp_path, session_token=TOKEN)
    with TestClient(app) as test_client:
        assert test_client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
        yield test_client


def _sensitive_pdf(path: Path) -> Path:
    """构造一张宽页，避免合成中文在源文件里先被自动折行。内容均为虚构测试数据。"""

    doc = fitz.open()
    page = doc.new_page(width=780, height=420)
    lines = [
        ("内部资料 · 星海计划（虚构演示）", 14),
        ("联系人：林晓岚（虚构姓名）", 12),
        ("联系电话：13800138000", 12),
        ("备用手机：13900139000", 12),
        ("电子邮箱：lin.xiaolan@example.test", 12),
        ("身份证号：11010519491231002X", 12),
        ("工资卡号：6222021234567894", 12),
        ("合作单位：晨星科技", 12),
        ("备注：以上均为虚构测试数据。", 12),
    ]
    y = 55
    for text, size in lines:
        page.insert_text((42, y), text, fontname="china-s", fontsize=size, color=(0.12, 0.16, 0.15))
        y += 38
    doc.set_metadata(
        {
            "title": "星海计划内部资料",
            "author": "晨星科技",
            "subject": "13800138000",
            "keywords": "lin.xiaolan@example.test",
            "creator": "虚构创建器",
            "producer": "虚构生成器",
        }
    )
    doc.save(path)
    doc.close()
    return path


def _stream_blob(path: Path) -> bytes:
    with fitz.open(path) as doc:
        return b"\n".join(filter(None, [path.read_bytes(), *(doc.xref_stream(x) or b"" for x in range(1, doc.xref_length()) if doc.xref_is_stream(x))]))


def test_pdf_redaction_removes_source_stream_text_and_overlay_rectangles(client: TestClient, tmp_path: Path):
    source = _sensitive_pdf(tmp_path / "星海计划_物理脱敏源_虚构.pdf")
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    with fitz.open(source) as original:
        original_text = original[0].get_text("text").replace("\n", "")
    assert "13800138000" in original_text and "星海计划" in original_text

    created = client.post("/api/projects", json={"keywords": ["星海计划", "晨星科技"], "name": "P1 PDF 物理脱敏（虚构）"})
    assert created.status_code == 201
    project_id = created.json()["id"]
    with source.open("rb") as handle:
        uploaded = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": (source.name, handle)},
            data={"relativePath": source.name},
        )
    assert uploaded.status_code == 201, uploaded.text
    record_id = uploaded.json()["recordId"]
    detail = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
    values = {hit["value"] for hit in detail["hits"]}
    assert {"13800138000", "13900139000", "lin.xiaolan@example.test", "11010519491231002X", "6222021234567894", "星海计划", "晨星科技"} <= values

    # 人工取消“晨星科技”：它应原样保留；其余命中必须从内容流中移除并由代号替换。
    kept = next(hit for hit in detail["hits"] if hit["value"] == "晨星科技")
    assert client.patch(f"/api/projects/{project_id}/hits/{kept['id']}", json={"accepted": False}).status_code == 200
    entities = client.get(f"/api/projects/{project_id}").json()["entities"]
    for original, alias in (("13800138000", "〈联系电话甲〉"), ("星海计划", "〈项目甲〉")):
        entity = next(item for item in entities if item["original"] == original)
        response = client.put(
            f"/api/projects/{project_id}/entities/{entity['entityId']}/alias",
            json={"alias": alias},
        )
        assert response.status_code == 200, response.text

    exported = client.post(f"/api/projects/{project_id}/exports")
    assert exported.status_code == 201, exported.text
    payload = exported.json()
    file_entry = payload["files"][0]
    output_path = Path(payload["redactedDirectory"]) / file_entry["relativePath"]
    assert output_path.is_file()
    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash

    removed = [
        "13800138000",
        "13900139000",
        "lin.xiaolan@example.test",
        "11010519491231002X",
        "6222021234567894",
        "星海计划",
    ]
    retained = ["晨星科技", "〈联系电话甲〉", "〈项目甲〉", "以上均为虚构测试数据"]
    with fitz.open(output_path) as doc, fitz.open(source) as before:
        assert doc.page_count == 1
        page = doc.load_page(0)
        extracted = page.get_text("text")
        compact = "".join(extracted.split())
        for original in removed:
            assert original not in extracted
            assert "".join(original.split()) not in compact
        for expected in retained:
            assert expected in extracted
        metadata = doc.metadata
        assert metadata.get("title") == ""
        assert metadata.get("author") == ""
        assert metadata.get("subject") == ""
        assert metadata.get("keywords") == ""
        assert doc.get_xml_metadata() == ""

        # fill=False 的真实内容流删除：不留下白色/黑色覆盖矩形或 redaction 注释。
        assert not list(page.annots() or [])
        assert page.get_drawings() == []
        output_stream = page.read_contents()
        input_stream = before.load_page(0).read_contents()
        assert output_stream != input_stream
        assert output_stream.count(b"BT") >= 1
        assert output_stream.count(b" re ") < input_stream.count(b" re ") or b" re " not in output_stream
        for original in removed:
            for encoded in (original.encode("utf-8"), original.encode("utf-16-be"), original.encode("utf-16-le")):
                assert encoded not in output_stream
                # 纯 ASCII 原文若被 PDF hex string 承载，也不得以 hex 形式残留。
                if original.isascii():
                    hexed = encoded.hex().encode("ascii")
                    assert hexed.lower() not in output_stream.lower()

    blob = _stream_blob(output_path)
    for original in removed:
        for encoded in (original.encode("utf-8"), original.encode("utf-16-be"), original.encode("utf-16-le")):
            assert encoded not in blob
    assert "".join(removed).encode("utf-8") not in blob

    # 负控：把原文仅放到 EOF 之后、页面文本提取看不到的位置，底层字节审计仍应拦截。
    tampered = tmp_path / "post_eof_residue.pdf"
    tampered.write_bytes(output_path.read_bytes() + b"\n% unreferenced residue outside EOF: 13800138000\n")
    with fitz.open(tampered) as doc:
        assert "13800138000" not in doc.load_page(0).get_text("text")
    with pytest.raises(EngineError, match="底层流校验未通过"):
        PdfEngine().verify(source, tampered, originals=["13800138000"])


def test_large_paste_restore_contract_exceeds_old_ui_limit(client: TestClient, tmp_path: Path):
    docx_path = build_docx(tmp_path / "large_paste_demo.docx")
    created = client.post("/api/projects", json={"name": "P1 大段文本还原（虚构）", "keywords": ["星海计划"]})
    assert created.status_code == 201
    project_id = created.json()["id"]
    with docx_path.open("rb") as handle:
        uploaded = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": (docx_path.name, handle)},
            data={"relativePath": docx_path.name},
        )
    assert uploaded.status_code == 201, uploaded.text
    exported = client.post(f"/api/projects/{project_id}/exports")
    assert exported.status_code == 201, exported.text
    payload = exported.json()
    export_id = payload["exportId"]
    entities = [entity for entity in payload["project"]["entities"] if entity["acceptedCount"] > 0]
    chosen = entities[:4]
    assert len(chosen) == 4

    block = "外部回复："
    expected_block = "外部回复："
    for index, entity in enumerate(chosen):
        block += f"字段{index}={{}}；".format(entity["alias"])
        expected_block += f"字段{index}={entity['original']}；"
    block += "未知代号〈不存在〉保持原样。\n"
    expected_block += "未知代号〈不存在〉保持原样。\n"
    repeats = (220_000 // len(block)) + 1
    text = block * repeats
    assert len(text) > 200_000  # 超过 P0 前端 maxLength，使用 20,000,000 字符的新上限。

    response = client.post(f"/api/projects/{project_id}/restore", json={"text": text, "exportId": export_id})
    assert response.status_code == 200, response.text
    restored = response.json()
    assert restored["text"] == expected_block * repeats
    assert restored["text"] != text
    assert restored["exportId"] == export_id
    assert restored["usedAliases"] == 4
    assert restored["replaced"] == repeats * sum(block.count(entity["alias"]) for entity in chosen)
    assert "〈不存在〉" in restored["text"]


def _scanned_sensitive_pdf(path: Path) -> Path:
    """人工合成的扫描件：整页只有位图，没有可检索文字层。"""

    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1400, 720), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 44)
    for index, line in enumerate((
        "内部资料：星海计划（虚构）",
        "联系电话：13800138000",
        "电子邮箱：lin.xiaolan@example.test",
        "合作单位：晨星科技",
    )):
        draw.text((70, 70 + index * 130), line, font=font, fill="black")
    raster = path.with_suffix(".scan.png")
    image.save(raster)
    doc = fitz.open()
    page = doc.new_page(width=700, height=360)
    page.insert_image(page.rect, filename=str(raster))
    doc.save(path)
    doc.close()
    return path


def test_scanned_pdf_local_ocr_and_pixel_level_redaction(client: TestClient, tmp_path: Path):
    source = _scanned_sensitive_pdf(tmp_path / "星海计划_扫描件_虚构.pdf")
    with fitz.open(source) as original:
        assert original[0].get_text("text").strip() == ""  # 源文件确无隐藏文本层。
        source_image = original.extract_image(original[0].get_images(full=True)[0][0])["image"]
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()

    created = client.post("/api/projects", json={"keywords": ["星海计划", "晨星科技"], "name": "扫描 PDF OCR 验收（虚构）"})
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]
    with source.open("rb") as handle:
        uploaded = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": (source.name, handle)},
            data={"relativePath": source.name},
        )
    assert uploaded.status_code == 201, uploaded.text
    record_id = uploaded.json()["recordId"]
    detail = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
    assert detail["record"]["coverage"]["imageOcr"] is True
    assert detail["record"]["coverage"]["ocrPages"] == [1]
    assert any(unit["kind"] == "pdf_ocr_text" for unit in detail["units"])
    values = {hit["value"] for hit in detail["hits"]}
    assert {"星海计划", "晨星科技", "13800138000", "lin.xiaolan@example.test"} <= values, values

    # 人工取消扫描页的一处命中：该处像素保留，其余命中必须在光栅像素中真正消失。
    kept = next(hit for hit in detail["hits"] if hit["value"] == "晨星科技")
    assert client.patch(f"/api/projects/{project_id}/hits/{kept['id']}", json={"accepted": False}).status_code == 200
    exported = client.post(f"/api/projects/{project_id}/exports")
    assert exported.status_code == 201, exported.text
    payload = exported.json()
    assert any("人工保留了 1 处命中" in warning for warning in payload["warnings"])
    output_path = Path(payload["redactedDirectory"]) / payload["files"][0]["relativePath"]
    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash
    with fitz.open(output_path) as output:
        page = output.load_page(0)
        assert len(page.get_images(full=True)) == 1
        output_image = output.extract_image(page.get_images(full=True)[0][0])["image"]
        assert output_image != source_image  # 新位图替换了整张原始扫描位图。
        extracted = "".join(page.get_text("text").split())
        for original in ("星海计划", "13800138000", "lin.xiaolan@example.test"):
            assert original not in extracted
        assert "〈自定义关键词" in extracted

    # 独立用实际导出的栅格像素重新 OCR，而不是只检查文本层。
    from offline_mask.engines.pdf import _ocr_lines_for, _ocr_text

    recognized = "".join(_ocr_text(_ocr_lines_for(output_path, 0)).split())
    assert recognized
    for original in ("星海计划", "13800138000", "lin.xiaolan@example.test"):
        assert original not in recognized, recognized
    assert "晨星科技" in recognized  # 人工保留的命中仍可被 OCR 看见。
    assert "内部资料" in recognized and "虚构" in recognized and "〈" in recognized
