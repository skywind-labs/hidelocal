from __future__ import annotations

from io import BytesIO
from pathlib import Path
import zipfile

from docx import Document
from docx.shared import Inches
from fastapi.testclient import TestClient
from PIL import Image as PILImage
import pytest

from offline_mask.engines.image import _OcrLine
from offline_mask.web.app import create_app


TOKEN = "embedded-media-inplace-session"
PHONE = "13900139000"
ALIAS_FRAGMENT = "手机号1"


def _source_docx(path: Path) -> None:
    stream = BytesIO()
    image = PILImage.new("RGB", (320, 80), "white")
    image.info["comment"] = b"private-original-metadata"
    image.save(stream, format="PNG", dpi=(96, 96), pnginfo=None)
    stream.seek(0)
    document = Document()
    document.add_paragraph("普通正文保留。")
    document.add_picture(stream, width=Inches(2))
    document.save(path)


@pytest.fixture
def pixel_aware_ocr(monkeypatch):
    import offline_mask.engines.image as image_engine

    def fake_ocr(frame):
        # The fixture is white with a dark safety block at the OCR bounds only after redaction.
        r, g, b = frame.convert("RGB").getpixel((150, 20))
        if r < 90 and g < 90 and b < 90:
            return [_OcrLine(f"联系：{ALIAS_FRAGMENT}", 8, 12, 310, 56)]
        return [_OcrLine(f"联系电话：{PHONE}", 8, 12, 310, 56)]

    monkeypatch.setattr(image_engine, "_ocr_lines", fake_ocr)


def _client_and_project(tmp_path: Path):
    app = create_app(tmp_path / "data", session_token=TOKEN)
    client = TestClient(app)
    client.__enter__()
    assert client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
    created = client.post("/api/projects", json={"name": "原位图片脱敏验收（虚构）", "keywords": []})
    assert created.status_code == 201
    project_id = created.json()["id"]
    source = tmp_path / "带图片.docx"
    _source_docx(source)
    with source.open("rb") as handle:
        response = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": (source.name, handle)},
            data={"relativePath": source.name},
        )
    assert response.status_code == 201, response.text
    return client, project_id


def test_docx_inplace_redaction_rewrites_bitmap_and_exposes_only_alias(tmp_path: Path, pixel_aware_ocr):
    client, project_id = _client_and_project(tmp_path)
    try:
        project = client.get(f"/api/projects/{project_id}").json()
        assert project["embeddedMediaPolicy"] == "strip"
        detail = client.get(f"/api/projects/{project_id}/records/{project['records'][0]['recordId']}").json()
        assert [hit["value"] for hit in detail["hits"]] == [PHONE]
        hit = detail["hits"][0]
        assert hit["accepted"] is True

        preview = client.get(f"/api/projects/{project_id}/records/{project['records'][0]['recordId']}/redacted").json()
        assert preview["summary"]["removedWithCarrier"] == 1
        assert PHONE not in "\n".join(unit.get("text", "") for unit in preview["units"])

        changed = client.put(f"/api/projects/{project_id}/export-options", json={"embeddedMediaPolicy": "redact"})
        assert changed.status_code == 200, changed.text
        assert changed.json()["embeddedMediaPolicy"] == "redact"
        preview = client.get(f"/api/projects/{project_id}/records/{project['records'][0]['recordId']}/redacted").json()
        assert preview["summary"]["replaced"] == 1
        assert preview["summary"]["removedWithCarrier"] == 0
        assert any(ALIAS_FRAGMENT in unit["text"] and "OCR" in unit["label"] for unit in preview["units"])

        exported = client.post(f"/api/projects/{project_id}/exports")
        assert exported.status_code == 201, exported.text
        info = exported.json()
        assert info["report"]["totals"]["removedWithCarrier"] == 0
        assert info["report"]["totals"]["replaced"] == 1
        assert info["report"]["embeddedMediaPolicy"] == "redact"
        entry = info["files"][0]
        download = client.get(f"/api/projects/{project_id}/exports/{info['exportId']}/files/{entry['recordId']}")
        assert download.status_code == 200
        output = tmp_path / "下载副本.docx"
        output.write_bytes(download.content)
        with zipfile.ZipFile(output) as archive:
            assert "word/media/image1.png" in archive.namelist()
            xml = "\n".join(
                archive.read(name).decode("utf-8", errors="ignore")
                for name in archive.namelist()
                if name.endswith((".xml", ".rels"))
            )
            assert PHONE not in xml
            assert 'descr="' not in xml and 'title="联系电话' not in xml
            image_bytes = archive.read("word/media/image1.png")
        encoded = PILImage.open(BytesIO(image_bytes)).convert("RGB")
        assert encoded.getpixel((150, 20)) == (23, 31, 43)

        # 导出文件已真正重写：重新走本机 OCR，识别到代号；原号码仅存在私有映射中。
        re_extract = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": (output.name, BytesIO(download.content))},
            data={"relativePath": "re-upload-redacted.docx"},
        )
        assert re_extract.status_code == 201, re_extract.text
        new_record_id = re_extract.json()["recordId"]
        new_detail = client.get(f"/api/projects/{project_id}/records/{new_record_id}").json()
        assert all(PHONE not in unit["text"] for unit in new_detail["units"])
        assert any("手机号" in unit["text"] for unit in new_detail["units"] if "OCR" in unit["label"])

        mapping = client.get(f"/api/projects/{project_id}/exports/{info['exportId']}/mapping").json()
        assert PHONE not in str(mapping)
        restored = client.post(
            f"/api/projects/{project_id}/restore",
            json={"exportId": info["exportId"], "text": "AI 回传：主号码 〈手机号1〉，同值时只还原一次。"},
        )
        assert restored.status_code == 200
        assert restored.json()["text"] == f"AI 回传：主号码 {PHONE}，同值时只还原一次。"
    finally:
        client.__exit__(None, None, None)


def test_docx_inplace_policy_keeps_explicitly_rejected_hit_and_validates_exactly(tmp_path: Path, pixel_aware_ocr):
    client, project_id = _client_and_project(tmp_path)
    try:
        assert client.put(f"/api/projects/{project_id}/export-options", json={"embeddedMediaPolicy": "redact"}).status_code == 200
        project = client.get(f"/api/projects/{project_id}").json()
        record_id = project["records"][0]["recordId"]
        detail = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
        rejected = client.patch(f"/api/projects/{project_id}/hits/{detail['hits'][0]['id']}", json={"accepted": False})
        assert rejected.status_code == 200, rejected.text
        exported = client.post(f"/api/projects/{project_id}/exports")
        assert exported.status_code == 201, exported.text
        info = exported.json()
        assert info["report"]["totals"]["retained"] == 1
        assert info["report"]["totals"]["replaced"] == 0
        entry = info["files"][0]
        download = client.get(f"/api/projects/{project_id}/exports/{info['exportId']}/files/{entry['recordId']}")
        assert download.status_code == 200
        output = tmp_path / "保留原文副本.docx"
        output.write_bytes(download.content)
        reproject = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": (output.name, BytesIO(download.content))},
            data={"relativePath": output.name},
        )
        assert reproject.status_code == 201, reproject.text
        new_record_id = reproject.json()["recordId"]
        new_detail = client.get(f"/api/projects/{project_id}/records/{new_record_id}").json()
        ocr_text = "\n".join(unit["text"] for unit in new_detail["units"] if "OCR" in unit["label"])
        assert PHONE in ocr_text
    finally:
        client.__exit__(None, None, None)


def test_pptx_inplace_redaction_keeps_only_redrawn_simple_bitmap(tmp_path: Path, pixel_aware_ocr):
    app = create_app(tmp_path / "data", session_token=TOKEN + "-pptx")
    with TestClient(app) as client:
        assert client.post("/api/session", headers={"x-session-token": TOKEN + "-pptx"}).status_code == 200
        pid = client.post("/api/projects", json={"name": "PPT 原位位图验收（虚构）", "keywords": []}).json()["id"]
        source = tmp_path / "带图片.pptx"
        stream = BytesIO()
        PILImage.new("RGB", (320, 80), "white").save(stream, format="PNG")
        png = stream.getvalue()
        fixture = Path(__file__).parent / "fixtures" / "synthetic_presentation.pptx"
        replacements = {"星海计划": "普通项目", "林晓岚": "普通联系人", "13800138000": "00000000000", "lin.xiaolan@example.test": "无邮箱", "晨星科技": "普通单位"}
        pic = '<p:pic><p:nvPicPr><p:cNvPr id="4" name="Picture 4"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="rIdImg"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x="508000" y="3000000"/><a:ext cx="2000000" cy="500000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
        with zipfile.ZipFile(fixture) as original, zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as target:
            for item in original.infolist():
                data = original.read(item.filename)
                if item.filename == "ppt/slides/slide1.xml":
                    xml = data.decode("utf-8").replace("</p:spTree>", pic + "</p:spTree>")
                    data = xml.encode("utf-8")
                elif item.filename == "ppt/slides/_rels/slide1.xml.rels":
                    data = data.decode("utf-8").replace("</Relationships>", '<Relationship Id="rIdImg" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/ocr-probe.png"/></Relationships>').encode("utf-8")
                elif item.filename == "[Content_Types].xml" and b'Extension="png"' not in data:
                    data = data.decode("utf-8").replace("</Types>", '<Default Extension="png" ContentType="image/png"/></Types>').encode("utf-8")
                if item.filename.endswith((".xml", ".rels")):
                    text = data.decode("utf-8")
                    for old, new in replacements.items():
                        text = text.replace(old, new)
                    data = text.encode("utf-8")
                target.writestr(item.filename, data)
            target.writestr("ppt/media/ocr-probe.png", png)
        uploaded = client.post(
            f"/api/projects/{pid}/records",
            files={"file": (source.name, source.read_bytes())},
            data={"relativePath": source.name},
        )
        assert uploaded.status_code == 201, uploaded.text
        rid = uploaded.json()["recordId"]
        detail = client.get(f"/api/projects/{pid}/records/{rid}").json()
        assert [hit["value"] for hit in detail["hits"]] == [PHONE]
        assert client.put(f"/api/projects/{pid}/export-options", json={"embeddedMediaPolicy": "redact"}).status_code == 200
        preview = client.get(f"/api/projects/{pid}/records/{rid}/redacted").json()
        assert preview["summary"]["replaced"] == 1 and preview["summary"]["removedWithCarrier"] == 0
        exported = client.post(f"/api/projects/{pid}/exports")
        assert exported.status_code == 201, exported.text
        eid = exported.json()["exportId"]
        redacted = client.get(f"/api/projects/{pid}/exports/{eid}/files/{rid}").content
        with zipfile.ZipFile(source) as original:
            original_png = original.read("ppt/media/ocr-probe.png")
        with zipfile.ZipFile(BytesIO(redacted)) as package:
            names = package.namelist()
            assert "ppt/media/ocr-probe.png" in names
            assert package.read("ppt/media/ocr-probe.png") != original_png
            picture_xml = "\n".join(package.read(n).decode("utf-8") for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
            assert "普通项目" in picture_xml and "rIdImg" in picture_xml
            image = PILImage.open(BytesIO(package.read("ppt/media/ocr-probe.png"))).convert("RGB")
            assert image.getpixel((150, 20)) == (23, 31, 43)
        restored = client.post(f"/api/projects/{pid}/restore", json={"exportId": eid, "text": "AI 回复：联系：〈手机号1〉"})
        assert restored.status_code == 200, restored.text
        assert restored.json()["text"].endswith("联系：" + PHONE)
