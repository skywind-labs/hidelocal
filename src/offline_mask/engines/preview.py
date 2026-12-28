"""Read-only original-layout preview rendered locally as PNG bytes.

Previews are deliberately separate from redacted exports: they show the uploaded
original layout to the local reviewer and never enter mappings, exports or the
audit log. PDF pages and raster images render directly in-process. Office layouts
are rendered on demand through the already optional local desktop Office bridge;
when that bridge is unavailable the caller receives a clear, non-fatal error and
can continue using the text-oriented manual review surface.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from .base import EngineError


PREVIEWABLE_FORMATS = frozenset(
    {"pdf", "png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp", "gif", "docx", "xlsx", "pptx"}
)
RASTER_PREVIEW_FORMATS = frozenset({"png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp", "gif"})


class PreviewUnsupportedError(EngineError):
    """The record format has no original-layout preview adapter."""


@dataclass(frozen=True)
class PreviewImage:
    data: bytes
    page: int
    pages: int
    source_format: str


@dataclass(frozen=True)
class PreviewHit:
    """Review metadata used only to draw local locator outlines; no source text is returned."""

    hit_id: str
    unit_id: str
    start: int
    end: int
    label: str
    alias: str
    accepted: bool
    mode: str
    note: str
    manual: bool


@dataclass(frozen=True)
class PreviewBox:
    hit_id: str
    x: float
    y: float
    width: float
    height: float
    label: str
    alias: str
    accepted: bool
    mode: str
    note: str
    manual: bool

    def as_dict(self) -> dict:
        return {
            "hitId": self.hit_id,
            "x": round(self.x, 6),
            "y": round(self.y, 6),
            "width": round(self.width, 6),
            "height": round(self.height, 6),
            "label": self.label,
            "alias": self.alias,
            "accepted": self.accepted,
            "mode": self.mode,
            "note": self.note,
            "manual": self.manual,
        }


@dataclass(frozen=True)
class PreviewOverlay:
    page: int
    supported: bool
    boxes: tuple[PreviewBox, ...]
    located_hits: int


def _render_pdf(data: bytes, page: int) -> PreviewImage:
    import fitz

    document = fitz.open(stream=data, filetype="pdf")
    try:
        page_count = document.page_count
        if page_count < 1:
            raise EngineError("此 PDF 没有可预览页面")
        if page < 1 or page > page_count:
            raise ValueError("page out of range")
        pdf_page = document.load_page(page - 1)
        rect = pdf_page.rect
        if rect.width <= 0 or rect.height <= 0:
            raise EngineError("此 PDF 页面尺寸无效，无法预览")
        # Bound the raster size sent to the local browser. Small pages remain legible
        # at 1.5x while poster-sized pages are capped at a reasonable preview width.
        scale = min(1.5, 1800.0 / rect.width, 2200.0 / rect.height)
        scale = max(scale, 0.05)
        pixmap = pdf_page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        return PreviewImage(pixmap.tobytes("png"), page, page_count, "pdf")
    finally:
        document.close()


def _render_raster(data: bytes, fmt: str, page: int) -> PreviewImage:
    from PIL import Image

    with Image.open(BytesIO(data)) as image:
        page_count = int(getattr(image, "n_frames", 1))
        if page_count < 1:
            page_count = 1
        if page < 1 or page > page_count:
            raise ValueError("page out of range")
        image.seek(page - 1)
        rgb = image.convert("RGB")
        try:
            rgb.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            out = BytesIO()
            rgb.save(out, format="PNG", optimize=True)
            return PreviewImage(out.getvalue(), page, page_count, fmt)
        finally:
            rgb.close()


def render_preview(source: Path, fmt: str, page: int = 1) -> PreviewImage:
    """Return one bounded PNG preview frame without changing the source file."""
    fmt = (fmt or "").lower()
    if fmt not in PREVIEWABLE_FORMATS:
        raise PreviewUnsupportedError("此格式暂不提供原版式预览，请使用文本预览或本机阅读器。")
    if page < 1:
        raise ValueError("page out of range")
    if not source.is_file():
        raise EngineError("原件工作副本不可用，无法生成预览")
    if fmt == "pdf":
        return _render_pdf(source.read_bytes(), page)
    if fmt in {"docx", "xlsx", "pptx"}:
        from .legacy import render_office_preview_pdf

        with TemporaryDirectory(prefix="offmask-preview-") as temporary:
            pdf_path = Path(temporary) / "preview.pdf"
            render_office_preview_pdf(source, fmt, pdf_path)
            return _render_pdf(pdf_path.read_bytes(), page)
    return _render_raster(source.read_bytes(), fmt, page)


def _box_from_rect(
    hit: PreviewHit,
    rect: tuple[float, float, float, float],
    page_width: float,
    page_height: float,
    padding: float = 0.0,
) -> PreviewBox | None:
    if page_width <= 0 or page_height <= 0:
        return None
    x0, y0, x1, y1 = rect
    if x1 <= x0 or y1 <= y0:
        return None
    x0 = max(0.0, x0 - padding)
    y0 = max(0.0, y0 - padding)
    x1 = min(page_width, x1 + padding)
    y1 = min(page_height, y1 + padding)
    return PreviewBox(
        hit.hit_id,
        x0 / page_width,
        y0 / page_height,
        (x1 - x0) / page_width,
        (y1 - y0) / page_height,
        hit.label,
        hit.alias,
        hit.accepted,
        hit.mode,
        hit.note,
        hit.manual,
    )


def _native_pdf_boxes(page_map, hits: list[PreviewHit], width: float, height: float) -> list[PreviewBox]:
    """Map native PDF hit ranges to line-union rectangles using the redaction char map."""
    boxes: list[PreviewBox] = []
    for hit in hits:
        if hit.start < 0 or hit.end <= hit.start or hit.end > len(page_map.chars):
            continue
        by_line: dict[int, list[tuple[float, float, float, float]]] = {}
        for index in range(hit.start, hit.end):
            char = page_map.chars[index]
            if char is not None:
                by_line.setdefault(char.line, []).append(char.bbox)
        for line_boxes in by_line.values():
            rect = (
                min(item[0] for item in line_boxes),
                min(item[1] for item in line_boxes),
                max(item[2] for item in line_boxes),
                max(item[3] for item in line_boxes),
            )
            box = _box_from_rect(hit, rect, width, height, padding=0.8)
            if box is not None:
                boxes.append(box)
    return boxes


def _ocr_line_boxes(
    lines,
    hits: list[PreviewHit],
    unit_id: str,
    width: float,
    height: float,
) -> list[PreviewBox]:
    """Locate OCR hits by the recognized text line; never guesses geometry outside that line."""
    boxes: list[PreviewBox] = []
    if width <= 0 or height <= 0:
        return boxes
    offset = 0
    for line in lines:
        line_end = offset + len(line.text)
        for hit in hits:
            if hit.unit_id != unit_id:
                continue
            if hit.start < line_end and hit.end > offset:
                box = _box_from_rect(hit, (line.x0, line.y0, line.x1, line.y1), width, height)
                if box is not None:
                    boxes.append(box)
        offset = line_end + 1
    return boxes


def locate_preview_hits(
    source: Path,
    fmt: str,
    page: int,
    hits: list[PreviewHit],
) -> PreviewOverlay:
    """Compute normalized hit locators for the original preview.

    Native PDF text uses the exact character boxes used by the physical redactor.
    Scanned PDF pages and raster images use local OCR line boxes. Office preview
    pages and plain-text formats deliberately report ``supported=False`` because
    their review units do not share a stable coordinate space with the rendered
    PDF page; the UI must not present approximate matches as exact locations.
    """
    fmt = (fmt or "").lower()
    if fmt not in {"pdf"} | RASTER_PREVIEW_FORMATS:
        return PreviewOverlay(page=max(1, page), supported=False, boxes=(), located_hits=0)
    if page < 1:
        raise ValueError("page out of range")
    if not source.is_file():
        raise EngineError("原件工作副本不可用，无法定位预览命中")

    boxes: list[PreviewBox] = []
    if fmt == "pdf":
        import fitz
        from .pdf import OCR_DPI, _collect_page_map, _ocr_lines_for

        document = fitz.open(stream=source.read_bytes(), filetype="pdf")
        try:
            if page > document.page_count:
                raise ValueError("page out of range")
            pdf_page = document.load_page(page - 1)
            rect = pdf_page.rect
            width, height = float(rect.width), float(rect.height)
            if width <= 0 or height <= 0:
                raise EngineError("此 PDF 页面尺寸无效，无法定位命中")
            page_map = _collect_page_map(pdf_page)
            unit_id = f"u{page:04d}"
            page_hits = [hit for hit in hits if hit.unit_id == unit_id]
            if page_map.text.strip():
                boxes = _native_pdf_boxes(page_map, page_hits, width, height)
            elif page_hits:
                lines = _ocr_lines_for(source, page - 1)
                raster_width = math.ceil(width * OCR_DPI / 72.0 - 1e-9)
                raster_height = math.ceil(height * OCR_DPI / 72.0 - 1e-9)
                boxes = _ocr_line_boxes(lines, page_hits, unit_id, raster_width, raster_height)
        finally:
            document.close()
    else:
        from .image import _ocr_lines, _read_frames

        frames, _durations = _read_frames(source)
        if page > len(frames):
            raise ValueError("page out of range")
        frame = frames[page - 1]
        unit_id = f"img:{page:04d}"
        frame_hits = [hit for hit in hits if hit.unit_id == unit_id]
        if frame_hits:
            lines = _ocr_lines(frame)
            boxes = _ocr_line_boxes(lines, frame_hits, unit_id, float(frame.width), float(frame.height))

    located = len({box.hit_id for box in boxes})
    return PreviewOverlay(page=page, supported=True, boxes=tuple(boxes), located_hits=located)
