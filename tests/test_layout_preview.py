"""原版式只读预览：PDF/位图在本机渲染，Office 为可选的本机转换增强。"""
from __future__ import annotations

import os
import math
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from offline_mask.engines.preview import PreviewUnsupportedError, render_preview
from offline_mask.web.app import create_app


def _png_dimensions(data: bytes) -> tuple[int, int]:
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(BytesIO(data)) as image:
        assert image.format == "PNG"
        return image.size


def test_pdf_preview_endpoint_is_local_png_with_bounded_pages(tmp_path: Path):
    import fitz

    source = tmp_path / "合成版式样本.pdf"
    pdf = fitz.open()
    for page_number in (1, 2):
        page = pdf.new_page(width=320, height=220)
        page.draw_rect(fitz.Rect(24, 24, 210, 68), color=(0.2, 0.4, 0.3), fill=(0.9, 0.95, 0.9))
        page.insert_text((34, 52), f"Local preview fixture - page {page_number}", fontsize=13)
    pdf.save(source)
    pdf.close()

    token = "pytest-layout-preview-session"
    app = create_app(tmp_path / "vault", session_token=token)
    with TestClient(app) as client:
        assert client.post("/api/session", headers={"x-session-token": token}).status_code == 200
        project_id = client.post("/api/projects", json={"name": "版式预览自检（虚构）", "keywords": []}).json()["id"]
        uploaded = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": (source.name, source.read_bytes(), "application/pdf")},
            data={"relativePath": source.name},
        )
        assert uploaded.status_code == 201, uploaded.text
        record_id = uploaded.json()["recordId"]
        endpoint = f"/api/projects/{project_id}/records/{record_id}/preview"

        first = client.get(endpoint)
        assert first.status_code == 200, first.text
        assert first.headers["content-type"] == "image/png"
        assert first.headers["cache-control"] == "no-store"
        assert first.headers["x-preview-page"] == "1"
        assert first.headers["x-preview-pages"] == "2"
        assert first.headers["x-preview-source-format"] == "pdf"
        assert "img-src 'self' data: blob:" in first.headers["content-security-policy"]
        assert "connect-src 'self'" in first.headers["content-security-policy"]
        assert _png_dimensions(first.content) == (480, 330)

        second = client.get(endpoint, params={"page": 2})
        assert second.status_code == 200
        assert second.headers["x-preview-page"] == "2"
        assert second.content != first.content

        for invalid in (0, 3, 999):
            bad = client.get(endpoint, params={"page": invalid})
            assert bad.status_code == 400
            assert bad.json()["error"]["code"] == "PREVIEW_PAGE_OUT_OF_RANGE"

        # A synthetic TXT has no visual layout adapter and falls back to the existing text UI.
        txt_upload = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": ("说明.txt", b"plain text", "text/plain")},
            data={"relativePath": "说明.txt"},
        )
        assert txt_upload.status_code == 201
        txt_id = txt_upload.json()["recordId"]
        unsupported = client.get(f"/api/projects/{project_id}/records/{txt_id}/preview")
        assert unsupported.status_code == 415
        assert unsupported.json()["error"]["code"] == "PREVIEW_FORMAT_UNSUPPORTED"

        # Preview is a read-only display: it creates no export or mapping and original stays untouched.
        refreshed = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
        assert refreshed["record"]["name"] == source.name
        assert not (tmp_path / "vault" / "projects" / project_id / "exports").exists()
        assert source.is_file()


def test_multi_frame_raster_preview_and_png_size_bound(tmp_path: Path):
    gif_path = tmp_path / "two-frames.gif"
    frames = [Image.new("RGB", (2000, 900), color) for color in ("#123456", "#abcdef")]
    frames[0].save(gif_path, save_all=True, append_images=frames[1:], duration=120, loop=0)
    first = render_preview(gif_path, "gif", 1)
    second = render_preview(gif_path, "gif", 2)
    assert first.pages == 2 and second.pages == 2
    assert first.page == 1 and second.page == 2
    assert first.data != second.data
    width, height = _png_dimensions(first.data)
    assert width <= 1600 and height <= 1600 and width >= height
    with pytest.raises(ValueError):
        render_preview(gif_path, "gif", 3)
    with pytest.raises(PreviewUnsupportedError):
        render_preview(gif_path, "txt", 1)


def _open_local_client(tmp_path: Path, token: str):
    app = create_app(tmp_path / "vault", session_token=token)
    client = TestClient(app)
    assert client.post("/api/session", headers={"x-session-token": token}).status_code == 200
    return client


def test_pdf_preview_overlay_locates_native_hits_without_exposing_values(tmp_path: Path):
    import fitz

    source = tmp_path / "定位合成样本.pdf"
    pdf = fitz.open()
    for text in ("Owner phone: 13800138000", "Backup phone: 13900139000"):
        page = pdf.new_page(width=320, height=220)
        page.insert_text((50, 100), text, fontsize=12)
    pdf.save(source)
    pdf.close()

    with _open_local_client(tmp_path, "pytest-preview-overlay-native") as client:
        project_id = client.post("/api/projects", json={"name": "定位自检（虚构）", "keywords": []}).json()["id"]
        uploaded = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": (source.name, source.read_bytes(), "application/pdf")},
            data={"relativePath": source.name},
        )
        assert uploaded.status_code == 201, uploaded.text
        record_id = uploaded.json()["recordId"]
        detail = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
        hits = detail["hits"]
        assert {hit["value"] for hit in hits} == {"13800138000", "13900139000"}
        endpoint = f"/api/projects/{project_id}/records/{record_id}/preview/overlay"

        first = client.get(endpoint, params={"page": 1})
        assert first.status_code == 200, first.text
        assert first.headers["cache-control"] == "no-store"
        body = first.json()
        assert body["supported"] is True
        assert body["page"] == 1 and body["sourceFormat"] == "pdf"
        assert body["locatedHits"] == 1 and len(body["boxes"]) == 1
        box = body["boxes"][0]
        first_hit = next(hit for hit in hits if hit["value"] == "13800138000")
        assert box["hitId"] == first_hit["id"]
        assert box["label"] == first_hit["displayLabel"]
        assert box["accepted"] is True and box["mode"] == "alias"
        assert box["alias"] == first_hit["alias"]
        assert 0.1 < box["x"] < 0.85 and 0.0 < box["width"] < 0.8
        assert 0.3 < box["y"] < 0.55 and 0.03 < box["height"] < 0.2
        assert 0 <= box["x"] and 0 <= box["y"] and box["x"] + box["width"] <= 1.0
        assert box["y"] + box["height"] <= 1.0
        # The locator layer carries review metadata only, never the original value.
        assert "value" not in box
        assert "13800138000" not in first.text and "13900139000" not in first.text

        # Review edits immediately drive the overlay's visual state; rejects stay locatable in grey.
        noted = client.patch(
            f"/api/projects/{project_id}/hits/{first_hit['id']}/note",
            json={"note": "本机复核备注（虚构）"},
        )
        assert noted.status_code == 200, noted.text
        rejected = client.patch(
            f"/api/projects/{project_id}/hits/{first_hit['id']}",
            json={"accepted": False},
        )
        assert rejected.status_code == 200, rejected.text
        after = client.get(endpoint, params={"page": 1}).json()["boxes"][0]
        assert after["accepted"] is False and after["note"] == "本机复核备注（虚构）"

        second = client.get(endpoint, params={"page": 2})
        assert second.status_code == 200
        second_body = second.json()
        second_hit = next(hit for hit in hits if hit["value"] == "13900139000")
        assert second_body["locatedHits"] == 1 and second_body["boxes"][0]["hitId"] == second_hit["id"]
        for invalid in (0, 3):
            bad = client.get(endpoint, params={"page": invalid})
            assert bad.status_code == 400
            assert bad.json()["error"]["code"] == "PREVIEW_PAGE_OUT_OF_RANGE"

        txt = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": ("无版式.txt", b"plain text", "text/plain")},
            data={"relativePath": "无版式.txt"},
        )
        assert txt.status_code == 201
        unsupported = client.get(
            f"/api/projects/{project_id}/records/{txt.json()['recordId']}/preview/overlay"
        )
        assert unsupported.status_code == 200
        assert unsupported.json()["supported"] is False and unsupported.json()["boxes"] == []


def test_raster_preview_overlay_uses_local_ocr_line_boxes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from offline_mask.engines import image as image_engine
    from offline_mask.engines.pdf import _OcrLine

    def fake_ocr(_frame):
        return [_OcrLine("联系电话：13800138000", 10.0, 20.0, 210.0, 50.0)]

    monkeypatch.setattr(image_engine, "_ocr_lines", fake_ocr)
    source = tmp_path / "定位位图样本.png"
    Image.new("RGB", (400, 200), "white").save(source)

    with _open_local_client(tmp_path, "pytest-preview-overlay-raster") as client:
        project_id = client.post("/api/projects", json={"name": "位图定位自检（虚构）", "keywords": []}).json()["id"]
        uploaded = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": (source.name, source.read_bytes(), "image/png")},
            data={"relativePath": source.name},
        )
        assert uploaded.status_code == 201, uploaded.text
        record_id = uploaded.json()["recordId"]
        detail = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
        assert any(hit["value"] == "13800138000" for hit in detail["hits"])

        overlay = client.get(
            f"/api/projects/{project_id}/records/{record_id}/preview/overlay",
            params={"page": 1},
        )
        assert overlay.status_code == 200, overlay.text
        body = overlay.json()
        assert body["supported"] is True and body["sourceFormat"] == "png"
        assert body["locatedHits"] == 1 and len(body["boxes"]) == 1
        box = body["boxes"][0]
        assert box["x"] == pytest.approx(10 / 400)
        assert box["y"] == pytest.approx(20 / 200)
        assert box["width"] == pytest.approx(200 / 400)
        assert box["height"] == pytest.approx(30 / 200)
        assert "13800138000" not in overlay.text
        # The same OCR line can locate a later hit on that line without duplicating the line.
        unit_id = body["boxes"][0]["hitId"]
        assert any(hit["id"] == unit_id and hit["unitId"] == "img:0001" for hit in detail["hits"])
        page3 = client.get(
            f"/api/projects/{project_id}/records/{record_id}/preview/overlay",
            params={"page": 3},
        )
        assert page3.status_code == 400


def test_scanned_pdf_preview_overlay_uses_ocr_line_coordinates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import fitz
    from offline_mask.engines import pdf as pdf_engine
    from offline_mask.engines.pdf import _OcrLine

    source = tmp_path / "扫描定位样本.pdf"
    pdf = fitz.open()
    pdf.new_page(width=320, height=220)  # no native text layer: OCR branch
    pdf.save(source)
    pdf.close()

    width = math.ceil(320 * pdf_engine.OCR_DPI / 72.0 - 1e-9)
    height = math.ceil(220 * pdf_engine.OCR_DPI / 72.0 - 1e-9)
    calls: list[int] = []

    def fake_lines(_path, page_index: int, dpi: int = pdf_engine.OCR_DPI):
        calls.append(page_index)
        return (_OcrLine("联系电话：13800138000", 89.0, 100.0, 445.0, 150.0),)

    monkeypatch.setattr(pdf_engine, "_ocr_lines_for", fake_lines)
    with _open_local_client(tmp_path, "pytest-preview-overlay-scan") as client:
        project_id = client.post("/api/projects", json={"name": "扫描定位自检（虚构）", "keywords": []}).json()["id"]
        uploaded = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": (source.name, source.read_bytes(), "application/pdf")},
            data={"relativePath": source.name},
        )
        assert uploaded.status_code == 201, uploaded.text
        record_id = uploaded.json()["recordId"]
        detail = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
        assert any(hit["value"] == "13800138000" for hit in detail["hits"])
        overlay = client.get(
            f"/api/projects/{project_id}/records/{record_id}/preview/overlay",
            params={"page": 1},
        )
        assert overlay.status_code == 200, overlay.text
        body = overlay.json()
        assert body["supported"] is True and body["locatedHits"] == 1
        box = body["boxes"][0]
        assert box["x"] == pytest.approx(89 / width, abs=1e-6)
        assert box["y"] == pytest.approx(100 / height, abs=1e-6)
        assert box["width"] == pytest.approx((445 - 89) / width, abs=1e-6)
        assert box["height"] == pytest.approx((150 - 100) / height, abs=1e-6)
        assert "13800138000" not in overlay.text
        assert 0 in calls


def test_preview_and_overlay_serialize_ephemeral_source_access(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """并行的预览与定位层共享同一密文记录时，不争用临时原件，也不留下明文副本。"""
    import fitz
    from offline_mask.engines import preview as preview_engine

    source = tmp_path / "并发预览定位样本.pdf"
    pdf = fitz.open()
    page = pdf.new_page(width=320, height=220)
    page.insert_text((50, 100), "Owner phone: 13800138000", fontsize=12)
    pdf.save(source)
    pdf.close()

    real_render = preview_engine.render_preview
    real_locate = preview_engine.locate_preview_hits
    tracking_lock = threading.Lock()
    active = 0
    peak = 0
    render_entered = threading.Event()
    release_render = threading.Event()

    def enter_engine() -> None:
        nonlocal active, peak
        with tracking_lock:
            active += 1
            peak = max(peak, active)

    def leave_engine() -> None:
        nonlocal active
        with tracking_lock:
            active -= 1

    def tracked_render(*args, **kwargs):
        enter_engine()
        render_entered.set()
        try:
            assert release_render.wait(5), "预览测试闸门等待超时"
            return real_render(*args, **kwargs)
        finally:
            leave_engine()

    def tracked_locate(*args, **kwargs):
        enter_engine()
        try:
            return real_locate(*args, **kwargs)
        finally:
            leave_engine()

    monkeypatch.setattr(preview_engine, "render_preview", tracked_render)
    monkeypatch.setattr(preview_engine, "locate_preview_hits", tracked_locate)

    with _open_local_client(tmp_path, "pytest-preview-concurrency") as client:
        project_id = client.post("/api/projects", json={"name": "并发预览自检（虚构）", "keywords": []}).json()["id"]
        uploaded = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": (source.name, source.read_bytes(), "application/pdf")},
            data={"relativePath": source.name},
        )
        assert uploaded.status_code == 201, uploaded.text
        record_id = uploaded.json()["recordId"]
        store = client.app.state.store
        project = store.get(project_id)
        record = project.records[record_id]
        # 模拟重启后状态：持久区只留密文，临时原件已封存。
        store.persistence.seal_sources(project)
        assert not record.source_path.exists()
        base = f"/api/projects/{project_id}/records/{record_id}/preview"

        with ThreadPoolExecutor(max_workers=2) as pool:
            rendering = pool.submit(client.get, base, params={"page": 1})
            assert render_entered.wait(5), "预览请求未进入渲染阶段"
            overlaying = pool.submit(client.get, f"{base}/overlay", params={"page": 1})
            time.sleep(0.35)
            # 同一记录必须等待前一个请求完成并重新封存，不能并行物化/删除同一原件。
            assert not overlaying.done(), "定位层请求绕过了同记录访问锁"
            assert peak == 1
            release_render.set()
            preview_response = rendering.result(timeout=15)
            overlay_response = overlaying.result(timeout=15)

        assert preview_response.status_code == 200, preview_response.text
        assert preview_response.headers["content-type"] == "image/png"
        assert overlay_response.status_code == 200, overlay_response.text
        assert overlay_response.json()["locatedHits"] == 1
        assert "13800138000" not in overlay_response.text
        assert peak == 1
        assert not record.source_path.exists()
        assert list(record.source_path.parent.glob("source.pdf*")) == []
        # 原件仍完好，下一次预览可独立物化并再次封存。
        again = client.get(f"{base}/overlay", params={"page": 1})
        assert again.status_code == 200 and again.json()["locatedHits"] == 1
        assert not record.source_path.exists()


@pytest.mark.skipif(
    os.environ.get("OFFLINE_MASK_OFFICE_PREVIEW") != "1",
    reason="桌面 Office 原版式预览为可选集成；设置 OFFLINE_MASK_OFFICE_PREVIEW=1 启用",
)
def test_optional_desktop_office_layout_preview(tmp_path: Path):
    """On a host with Word/Excel/PowerPoint, all three native formats render to PDF then PNG."""
    import fitz
    from docx import Document
    from openpyxl import Workbook

    docx_path = tmp_path / "preview.docx"
    doc = Document()
    doc.add_heading("原版式预览合成样本", level=1)
    doc.add_paragraph("仅用于本机离线渲染自检，示例号码 00000000000。")
    doc.save(docx_path)

    xlsx_path = tmp_path / "preview.xlsx"
    wb = Workbook()
    wb.active["A1"] = "原版式预览合成样本"
    wb.active["A2"] = "仅用于本机离线渲染自检"
    wb.save(xlsx_path)

    pptx_path = tmp_path / "preview.pptx"
    # Reuse the already synthetic, Office-generated presentation fixture.
    shutil.copyfile(Path(__file__).parent / "fixtures" / "synthetic_presentation.pptx", pptx_path)

    for path, fmt in ((docx_path, "docx"), (xlsx_path, "xlsx"), (pptx_path, "pptx")):
        preview = render_preview(path, fmt, 1)
        assert preview.pages >= 1 and preview.page == 1
        width, height = _png_dimensions(preview.data)
        assert width > 100 and height > 100
        # The temporary PDF must be gone with its private temp directory.
        with fitz.open(stream=preview.data, filetype="png") as image_doc:
            assert image_doc.page_count == 1
