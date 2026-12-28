from __future__ import annotations

import math
import os
import threading
from functools import lru_cache
from io import BytesIO
from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageDraw

from ..domain.contracts import Extraction, Unit
from ..domain.task_control import checkpoint as cancellation_checkpoint
from .base import EngineError, RedactionEdit, validate_zip  # noqa: F401
from .image import _ocr_lines as _ocr_pil_lines


MAX_PDF_PAGES = 5000
MAX_PDF_OCR_IMAGES = 120
ALIAS_FONT = "china-s"
OCR_DPI = 200
_OCR_LOCK = threading.Lock()
_OCR_ENGINE = None
_OCR_IMPORT_ERROR: str | None = None


@dataclass(frozen=True)
class _Char:
    bbox: tuple[float, float, float, float]
    origin: tuple[float, float]
    size: float
    line: int


@dataclass
class _PageMap:
    text: str
    chars: list[_Char | None]


@dataclass(frozen=True)
class _OcrLine:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


def _rapidocr_engine():
    """Lazy-load the bundled local OCR model. No remote endpoint or cloud SDK is used."""

    global _OCR_ENGINE, _OCR_IMPORT_ERROR
    if _OCR_ENGINE is not None:
        return _OCR_ENGINE
    try:
        from rapidocr_onnxruntime import RapidOCR
    except Exception as exc:  # optional dependency
        _OCR_IMPORT_ERROR = type(exc).__name__
        return None
    with _OCR_LOCK:
        if _OCR_ENGINE is None:
            _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _ocr_engine_label() -> str:
    """报告实际加载的本地 OCR 版本，避免把某一台机器的版本号写进源代码。"""
    if _rapidocr_engine() is None:
        return "unavailable"
    try:
        from importlib.metadata import version

        return f"rapidocr-onnxruntime-{version('rapidocr-onnxruntime')}-local"
    except Exception:
        return "rapidocr-onnxruntime-local"


def _file_stamp(path: Path) -> str:
    stat = path.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}"


@lru_cache(maxsize=96)
def _ocr_page_cached(path_text: str, stamp: str, page_index: int, dpi: int) -> tuple[_OcrLine, ...]:
    del stamp  # cache key only
    engine = _rapidocr_engine()
    if engine is None:
        return ()
    doc = fitz.open(path_text)
    try:
        page = doc.load_page(page_index)
        pix = page.get_pixmap(matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0), colorspace=fitz.csRGB, alpha=False)
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        import numpy as np

        with _OCR_LOCK:
            result, _elapsed = engine(np.asarray(image))
        lines: list[_OcrLine] = []
        for item in result or []:
            if not item or len(item) < 2:
                continue
            box, raw_text = item[0], item[1]
            confidence = float(item[2]) if len(item) > 2 else 1.0
            text = str(raw_text).strip()
            if not text or confidence < 0.35:
                continue
            try:
                xs = [float(point[0]) for point in box]
                ys = [float(point[1]) for point in box]
            except Exception:
                continue
            if len(xs) < 2 or max(xs) <= min(xs) or max(ys) <= min(ys):
                continue
            lines.append(_OcrLine(text, min(xs), min(ys), max(xs), max(ys)))
        lines.sort(key=lambda l: (round(l.y0 / 8), l.x0))
        return tuple(lines)
    finally:
        doc.close()


def _ocr_lines_for(path: Path, page_index: int, dpi: int = OCR_DPI) -> tuple[_OcrLine, ...]:
    cancellation_checkpoint()
    try:
        stamp = _file_stamp(path)
        return _ocr_page_cached(str(path.resolve()), stamp, page_index, dpi)
    except Exception as exc:
        raise EngineError("本地 OCR 识别失败") from exc


def _ocr_text(lines: list[_OcrLine] | tuple[_OcrLine, ...]) -> str:
    return "\n".join(line.text for line in lines)


def _load_embedded_image(doc: fitz.Document, xref: int) -> Image.Image:
    """Decode one image XObject to RGB without executing any embedded content."""

    try:
        pix = fitz.Pixmap(doc, xref)
        if pix.colorspace is None or pix.width <= 0 or pix.height <= 0:
            raise EngineError("图片对象不是可解码位图")
        return Image.open(BytesIO(pix.tobytes("png"))).convert("RGB")
    except Exception as exc:
        raise EngineError("PDF 内嵌图片解码失败") from exc


def _alias_overlay(text: str) -> Image.Image:
    """Rasterize a standalone alias locally with the bundled MuPDF CJK font."""

    doc = fitz.open()
    try:
        width = max(64, int(len(text) * 32 + 16))
        page = doc.new_page(width=width, height=52)
        page.insert_text((4, 36), text, fontname=ALIAS_FONT, fontsize=28, color=(0, 0, 0))
        pix = page.get_pixmap(alpha=True, colorspace=fitz.csRGB)
        image = Image.open(BytesIO(pix.tobytes("png"))).convert("RGBA")
        bbox = image.getchannel("A").getbbox()
        return image.crop(bbox) if bbox else image
    finally:
        doc.close()


def _redact_ocr_bitmap(
    image: Image.Image,
    lines: list[_OcrLine] | tuple[_OcrLine, ...],
    edits: list[RedactionEdit],
    *,
    overlays: bool = True,
) -> Image.Image:
    """Overwrite matched glyph pixels in an RGB bitmap and optionally burn aliases."""

    spans = _ocr_edit_spans(lines, edits)
    draw = ImageDraw.Draw(image)
    aliases: dict[str, Image.Image] = {}
    for line_index, local_start, local_end, edit in spans:
        line = lines[line_index]
        x0 = _weighted_x(line.text, local_start, line.x0, line.x1)
        x1 = _weighted_x(line.text, local_end, line.x0, line.x1)
        left = max(0, int(math.floor(x0)) - 1)
        top = max(0, int(math.floor(line.y0)) - 1)
        right = min(image.width, int(math.ceil(x1)) + 1)
        bottom = min(image.height, int(math.ceil(line.y1)) + 1)
        if right <= left or bottom <= top:
            raise EngineError("内嵌图片 OCR 命中区域为空，已中止导出")
        draw.rectangle((left, top, right - 1, bottom - 1), fill=(255, 255, 255))
        if overlays:
            alias = aliases.setdefault(edit.alias, _alias_overlay(edit.alias))
            available_w = max(1, right - left - 2)
            available_h = max(1, bottom - top - 2)
            scale = min(1.0, available_w / alias.width, available_h / alias.height)
            if scale < 1.0:
                size = (max(1, int(alias.width * scale)), max(1, int(alias.height * scale)))
                alias = alias.resize(size, Image.Resampling.LANCZOS)
            image.paste(alias, (left + 1, top + (bottom - top - alias.height) // 2), alias)
    return image


def _replace_embedded_images(doc: fitz.Document, edits_by_unit: dict[str, list[RedactionEdit]]) -> bool:
    """Replace each selected image XObject globally with a newly rasterized redacted PNG."""

    replaced = False
    pages_with_images: dict[int, list[int]] | None = None
    for unit_id in sorted(edits_by_unit):
        if not unit_id.startswith("img-x"):
            continue
        edits = edits_by_unit[unit_id]
        if not edits:
            continue
        try:
            xref = int(unit_id[5:])
        except ValueError as exc:
            raise EngineError("PDF 内嵌图片单元标识无效") from exc
        cancellation_checkpoint()
        image = _load_embedded_image(doc, xref)
        lines = _ocr_pil_lines(image)
        try:
            redacted = _redact_ocr_bitmap(image, lines, edits)
            buffer = BytesIO()
            redacted.save(buffer, format="PNG")
            png = buffer.getvalue()
            if pages_with_images is None:
                pages_with_images = {}
                for page_index in range(doc.page_count):
                    cancellation_checkpoint()
                    for info in doc.load_page(page_index).get_images(full=True):
                        pages_with_images.setdefault(int(info[0]), []).append(page_index)
            targets = pages_with_images.get(xref, [])
            if not targets:
                raise EngineError("PDF 内嵌图片对象在页面资源中不存在")
            # replace_image 改写 xref 的对象定义，保留所有页上的显示位置/尺寸；
            # 因此复用同一 XObject 的页面会同步显示替换后的图片，只调用一次即可。
            cancellation_checkpoint()
            doc.load_page(targets[0]).replace_image(xref, stream=png)
            replaced = True
        except EngineError:
            raise
        except Exception as exc:
            raise EngineError("PDF 内嵌图片脱敏失败") from exc
    return replaced


def _weighted_x(text: str, pos: int, x0: float, x1: float) -> float:
    """Approximate OCR glyph widths: CJK/full-width = 1, ASCII = 0.56."""

    weights = [1.0 if ord(ch) > 0x2E7F else 0.56 for ch in text]
    total = sum(weights) or 1.0
    before = sum(weights[: max(0, min(pos, len(weights)))])
    return x0 + (x1 - x0) * before / total


def _ocr_edit_spans(lines: list[_OcrLine] | tuple[_OcrLine, ...], edits: list[RedactionEdit]) -> list[tuple[int, int, int, RedactionEdit]]:
    """Validate OCR-unit edits and return (line_index, local_start, local_end, edit)."""

    spans: list[tuple[int, int, int, RedactionEdit]] = []
    cursor = 0
    line_ranges: list[tuple[int, int]] = []
    offset = 0
    for line in lines:
        line_ranges.append((offset, offset + len(line.text)))
        offset += len(line.text) + 1
    for edit in edits:
        if edit.start < cursor or edit.end <= edit.start or edit.end > offset:
            raise EngineError("PDF OCR 页面内的脱敏区间重叠或不合法")
        cursor = edit.end
        for line_index, (start, end) in enumerate(line_ranges):
            overlap_start = max(edit.start, start)
            overlap_end = min(edit.end, end)
            if overlap_start < overlap_end:
                spans.append((line_index, overlap_start - start, overlap_end - start, edit))
    if not spans:
        raise EngineError("PDF OCR 命中区间没有可定位文字，已中止导出")
    return spans


def _rasterize_ocr_page(
    page: fitz.Page,
    lines: tuple[_OcrLine, ...],
    edits: list[RedactionEdit],
    dpi: int = OCR_DPI,
) -> tuple[bytes, list[tuple[float, float, float, str]]]:
    """White out matched glyph pixels on a fresh raster; return PNG + alias overlays in PDF points."""

    spans = _ocr_edit_spans(lines, edits)
    scale = dpi / 72.0
    try:
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    except Exception as exc:
        raise EngineError("扫描 PDF 页面光栅化失败") from exc
    draw = ImageDraw.Draw(image)
    overlays: list[tuple[float, float, float, str]] = []
    for line_index, local_start, local_end, edit in spans:
        line = lines[line_index]
        x0 = _weighted_x(line.text, local_start, line.x0, line.x1)
        x1 = _weighted_x(line.text, local_end, line.x0, line.x1)
        # Pad generously (3.5 pt horizontally, 1.25 pt vertically) to remove OCR-box
        # approximation error and antialiasing halos; clamp to the detected line box.
        pad_x = dpi * 3.5 / 72.0
        pad_y = dpi * 1.25 / 72.0
        rect = (
            max(0, int(math.floor(max(line.x0 - pad_x, x0 - pad_x)))),
            max(0, int(math.floor(line.y0 - pad_y))),
            min(pix.width, int(math.ceil(min(line.x1 + pad_x, x1 + pad_x)))),
            min(pix.height, int(math.ceil(line.y1 + pad_y))),
        )
        if rect[2] <= rect[0] or rect[3] <= rect[1]:
            raise EngineError("扫描 PDF 命中区域的 OCR 坐标无效，已中止导出")
        # This changes the actual RGB pixels that held the sensitive glyphs; no original image
        # object or hidden OCR layer is carried into the new output document.
        draw.rectangle(rect, fill=(255, 255, 255))
        if edit.alias:
            fontsize = max(5.0, min((line.y1 - line.y0) / scale * 0.86, 18.0))
            origin_x = (rect[0] + 2.0) / scale
            baseline_y = (line.y1 / scale) - 0.18 * ((line.y1 - line.y0) / scale)
            # Keep the alias inside the erased span so neighbouring approved text is not covered.
            try:
                text_width = fitz.get_text_length(edit.alias, fontname=ALIAS_FONT, fontsize=fontsize)
                available = max(3.0, ((rect[2] - rect[0]) / scale) - 2.5)
                if text_width > available and text_width > 0:
                    fontsize = max(2.5, fontsize * available / text_width)
            except Exception:
                pass
            overlays.append((origin_x, baseline_y, fontsize, edit.alias))
    buffer = BytesIO()
    try:
        image.save(buffer, format="PNG", optimize=False)
    except Exception as exc:
        raise EngineError("扫描 PDF 脱敏像素写入失败") from exc
    return buffer.getvalue(), overlays


def _collect_page_map(page: fitz.Page) -> _PageMap:
    """把 PyMuPDF rawdict 展平成字符级索引，保证原文偏移和字形矩形一一对应。"""

    try:
        data = page.get_text("rawdict")
    except Exception as exc:  # pragma: no cover - 取决于第三方解析器异常类型
        raise EngineError("PDF 页面文本解析失败") from exc
    pieces: list[str] = []
    chars: list[_Char | None] = []
    line_seq = 0
    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            line_has_content = False
            line_chars: list[tuple[str, _Char | None]] = []
            for span in line.get("spans", []):
                size = float(span.get("size") or 10.0)
                for ch in span.get("chars", []):
                    c = ch.get("c") or ""
                    if not c:
                        continue
                    bbox = ch.get("bbox")
                    origin = ch.get("origin")
                    info: _Char | None = None
                    if bbox and len(bbox) == 4 and origin and len(origin) == 2:
                        x0, y0, x1, y1 = (float(v) for v in bbox)
                        ox, oy = float(origin[0]), float(origin[1])
                        if all(math.isfinite(v) for v in (x0, y0, x1, y1, ox, oy)) and x1 > x0 and y1 > y0:
                            info = _Char((x0, y0, x1, y1), (ox, oy), size, line_seq)
                    if info is None and not c.isspace():
                        # 无字形矩形的非空白字符不能跨过它做匹配，否则脱敏位置不可靠。
                        c = "\uFFFD"
                    line_chars.append((c, info))
                    if not c.isspace():
                        line_has_content = True
            if not line_chars:
                continue
            if pieces and pieces[-1] != "\n":
                pieces.append("\n")
                chars.append(None)
            for c, info in line_chars:
                pieces.append(c)
                chars.append(info if info is not None and not c.isspace() else None)
            line_seq += 1
    return _PageMap(text="".join(pieces), chars=chars)


def _remove_annotations(page: fitz.Page) -> None:
    try:
        annots = list(page.annots() or [])
    except Exception:
        annots = []
    for annot in annots:
        try:
            page.delete_annot(annot)
        except Exception:
            pass


def _redaction_constants() -> tuple[int, int, int]:
    images = int(getattr(fitz, "PDF_REDACT_IMAGE_REMOVE", 2))
    graphics = int(getattr(fitz, "PDF_REDACT_LINE_ART_REMOVE_IF_COVERED", 1))
    text = int(getattr(fitz, "PDF_REDACT_TEXT_REMOVE", 0))
    return images, graphics, text


def _raw_needle_variants(value: str) -> set[bytes]:
    """生成用于底层字节审计的常见编码；这只是语义文本校验之外的纵深检查。"""

    variants: set[bytes] = set()
    forms = {value}
    compact = "".join(value.split())
    if compact:
        forms.add(compact)
    for form in forms:
        # 过短的文本容易与 PDF 操作符、字体或资源名偶然重合，交由上方语义提取断言覆盖。
        if len(form) < 4:
            continue
        for payload in (
            form.encode("utf-8"),
            form.encode("utf-16-be"),
            form.encode("utf-16-le"),
        ):
            variants.add(payload)
            # PDF 的十六进制字符串 <...>（如 CID/UTF-16 文本）在内容流里是 ASCII hex。
            encoded = payload.hex().encode("ascii")
            variants.add(encoded)
            variants.add(encoded.upper())
    return variants


def _find_raw_residue(doc: fitz.Document, raw: bytes, originals: list[str]) -> bool:
    """检查未压缩文件与所有已解压流中的原文编码，防止已删字形之外仍有残留。"""

    haystacks = [raw]
    for xref in range(1, doc.xref_length()):
        try:
            if doc.xref_is_stream(xref):
                stream = doc.xref_stream(xref)
                if stream:
                    haystacks.append(stream)
        except Exception:
            # 损坏/不可解码的非内容对象不影响主验证；已提取的页面文字仍须通过严格断言。
            continue
    for needle in originals:
        variants = _raw_needle_variants(needle)
        if variants and any(variant in hay for hay in haystacks for variant in variants):
            return True
    return False


class PdfEngine:
    name = "pdf-pymupdf"
    format = "pdf"

    def extract(self, path: Path, *, display_name: str = "") -> Extraction:
        try:
            doc = fitz.open(path)
        except Exception as exc:
            raise EngineError("无法打开 PDF，文件可能损坏或不是 PDF") from exc
        try:
            if doc.needs_pass or doc.is_encrypted:
                raise EngineError("PDF 已加密或需要口令，P0 不处理加密 PDF")
            if doc.page_count > MAX_PDF_PAGES:
                raise EngineError("PDF 页数超过 P0 安全上限")
            units: list[Unit] = []
            warnings: list[str] = []
            image_count = 0
            annot_count = 0
            ocr_pages: list[int] = []
            ocr_failed_pages: list[int] = []
            ocr_missing_text_pages: list[int] = []
            native_pages = 0
            embedded_ocr = 0
            embedded_failed = 0
            embedded_oversize = 0
            embedded_truncated = 0
            seen_embedded: set[int] = set()
            for page_index in range(doc.page_count):
                cancellation_checkpoint()
                page = doc.load_page(page_index)
                if page.first_annot is not None:
                    annot_count += len(list(page.annots() or []))
                try:
                    image_count += len(page.get_images(full=True))
                except Exception:
                    pass
                page_map = _collect_page_map(page)
                # 无文本层页面由整页扫描 OCR 处理；内嵌图片单元只补足“有文本层页面”
                # 中被原生提取忽略的截图/插图文字，避免同一区域在命中列表中重复出现。
                if page_map.text.strip() and _rapidocr_engine() is not None:
                    for info in page.get_images(full=True):
                        cancellation_checkpoint()
                        try:
                            xref = int(info[0])
                        except (TypeError, ValueError, IndexError):
                            continue
                        if xref in seen_embedded:
                            continue
                        seen_embedded.add(xref)
                        if len(seen_embedded) > MAX_PDF_OCR_IMAGES:
                            embedded_truncated += 1
                            continue
                        try:
                            embedded_image = _load_embedded_image(doc, xref)
                            if embedded_image.width * embedded_image.height > 40_000_000:
                                embedded_oversize += 1
                                continue
                            image_lines = _ocr_pil_lines(embedded_image)
                        except EngineError:
                            embedded_failed += 1
                            continue
                        if image_lines:
                            native_compact = "".join(ch.lower() for ch in page_map.text if ch.isalnum())
                            image_compact = "".join(ch.lower() for ch in _ocr_text(image_lines) if ch.isalnum())
                            # OCR 过扫描件常同时带“不可见文本层 + 原始图像”。文本层已经完整
                            # 覆盖该图像文字时跳过图片单元，避免同一敏感字符串重复命中。
                            if not image_compact or image_compact in native_compact:
                                continue
                            embedded_ocr += 1
                            units.append(
                                Unit(
                                    id=f"img-x{xref}",
                                    kind="pdf_embedded_image_text",
                                    label=f"内嵌图片 {embedded_ocr}（本地 OCR 文本）",
                                    text=_ocr_text(image_lines),
                                )
                            )
                if page_map.text.strip():
                    native_pages += 1
                    units.append(
                        Unit(
                            id=f"u{page_index + 1:04d}",
                            kind="pdf_page_text",
                            label=f"第 {page_index + 1} 页文本",
                            text=page_map.text,
                        )
                    )
                elif _rapidocr_engine() is not None:
                    try:
                        lines = _ocr_lines_for(path, page_index)
                    except Exception:
                        ocr_failed_pages.append(page_index + 1)
                        continue
                    if lines:
                        ocr_pages.append(page_index + 1)
                        units.append(
                            Unit(
                                id=f"u{page_index + 1:04d}",
                                kind="pdf_ocr_text",
                                label=f"第 {page_index + 1} 页 OCR 文本（本地扫描识别）",
                                text=_ocr_text(lines),
                            )
                        )
                    else:
                        ocr_missing_text_pages.append(page_index + 1)
            if not units:
                if _rapidocr_engine() is None:
                    warnings.append("未提取到可检索文本；本机 RapidOCR 未安装，扫描件未识别，请安装快速 OCR 依赖后重试。")
                else:
                    warnings.append("未识别到可检索文本；扫描页可能为空白、清晰度不足或纯图形。")
            elif ocr_pages:
                warnings.append(
                    f"第 {', '.join(map(str, ocr_pages))} 页无文本层，已由本地 RapidOCR 识别；导出含命中的扫描页时会重建成全新光栅页面，在图像实际像素上抹除敏感文字，不再保留原始扫描图层。"
                )
            if ocr_failed_pages:
                warnings.append(f"第 {', '.join(map(str, ocr_failed_pages))} 页本地 OCR 失败，图片内文字未识别，请人工检查。")
            if ocr_missing_text_pages:
                warnings.append(f"第 {', '.join(map(str, ocr_missing_text_pages))} 页本地 OCR 未识别到文字，请确认是否为空白页或纯图形。")
            if embedded_ocr:
                warnings.append(f"已用本地 OCR 识别 {embedded_ocr} 个内嵌图片；导出被选中的命中时会重新绘制该图片像素，抹除原文并烧录代号，不再保留原图像流。相同图片对象跨页复用时共享一个命中单元。")
            if image_count and not ocr_pages and not embedded_ocr:
                warnings.append(f"PDF 含 {image_count} 个图片对象；有文本层或 OCR 未取到文字的图片内嵌内容可能未被识别，请人工检查印章、截图等图片区域。")
            if embedded_failed:
                warnings.append(f"{embedded_failed} 个内嵌图片解码或本地 OCR 失败，请人工检查。")
            if embedded_oversize:
                warnings.append(f"{embedded_oversize} 个内嵌图片超过 4000 万像素安全上限，未进行 OCR，请人工检查。")
            if embedded_truncated:
                warnings.append(f"内嵌图片数量超过 {MAX_PDF_OCR_IMAGES} 个 OCR 上限，其余 {embedded_truncated} 个未识别，请人工检查。")
            if annot_count:
                warnings.append(f"PDF 含 {annot_count} 个批注/表单外观对象；批注不在命中列表中，导出时会移除全部注释。")
            if doc.is_form_pdf:
                warnings.append("PDF 含表单域；表单值不在命中列表中，导出时会扁平化/重置表单并移除 XFA。")
            try:
                if doc.embfile_count():
                    warnings.append("PDF 含附件，不解析附件内容；导出时会移除全部嵌入附件。")
            except Exception:
                pass
            if doc.metadata and any(doc.metadata.values()):
                warnings.append("PDF 含文档元数据；元数据不在命中列表中，导出时会清空。")
            return Extraction(
                format="pdf",
                adapter=self.name,
                units=units,
                warnings=warnings,
                coverage={
                    "textExtraction": True,
                    "imageOcr": bool(ocr_pages or embedded_ocr),
                    "ocrEngine": _ocr_engine_label(),
                    "nativeTextPages": native_pages,
                    "ocrPages": ocr_pages,
                    "pages": doc.page_count,
                    "imageObjects": image_count,
                    "embeddedOcrImages": embedded_ocr,
                },
            )
        finally:
            doc.close()

    def render(
        self,
        source_path: Path,
        dest_path: Path,
        *,
        edits_by_unit: dict[str, list[RedactionEdit]],
    ) -> None:
        try:
            doc = fitz.open(source_path)
        except Exception as exc:
            raise EngineError("无法打开 PDF 进行导出") from exc
        tmp = dest_path.with_suffix(dest_path.suffix + ".tmp")
        try:
            if doc.needs_pass or doc.is_encrypted:
                raise EngineError("PDF 已加密或需要口令，P0 不处理加密 PDF")
            if doc.page_count > MAX_PDF_PAGES:
                raise EngineError("PDF 页数超过 P0 安全上限")
            _replace_embedded_images(doc, edits_by_unit)
            # page_index -> (clean PNG bytes, alias overlays in PDF points)
            rasterized: dict[int, tuple[bytes, list[tuple[float, float, float, str]]]] = {}
            for page_index in range(doc.page_count):
                cancellation_checkpoint()
                page = doc.load_page(page_index)
                _remove_annotations(page)
                unit_id = f"u{page_index + 1:04d}"
                edits = sorted(edits_by_unit.get(unit_id, []), key=lambda e: (e.start, e.end))
                if not edits:
                    continue
                page_map = _collect_page_map(page)
                if not page_map.text.strip():
                    # Image-only / scanned page: rebuild this whole page from a fresh raster so
                    # the original scanned image object is never carried into the export.
                    lines = _ocr_lines_for(source_path, page_index)
                    if not lines:
                        raise EngineError("扫描 PDF 页面需要脱敏，但未找到可定位的 OCR 文本")
                    rasterized[page_index] = _rasterize_ocr_page(page, lines, edits)
                    continue
                insertions = self._apply_page_edits(page, page_map, edits)
                if not insertions:
                    continue
                images, graphics, text_mode = _redaction_constants()
                try:
                    page.apply_redactions(images=images, graphics=graphics, text=text_mode)
                except Exception as exc:
                    raise EngineError("PDF 页面内容流脱敏失败") from exc
                for origin, alias, fontsize in insertions:
                    try:
                        page.insert_text(
                            origin,
                            alias,
                            fontsize=fontsize,
                            fontname=ALIAS_FONT,
                            color=(0.0, 0.0, 0.0),
                            overlay=True,
                        )
                    except Exception as exc:
                        raise EngineError("PDF 代号文本写入失败") from exc
            try:
                doc.set_metadata({})
                doc.del_xml_metadata()
                doc.scrub(
                    attached_files=True,
                    clean_pages=True,
                    embedded_files=True,
                    hidden_text=True,
                    javascript=True,
                    metadata=True,
                    redactions=True,
                    remove_links=True,
                    reset_fields=True,
                    reset_responses=True,
                    thumbnails=True,
                    xml_metadata=True,
                )
            except Exception as exc:
                raise EngineError("PDF 隐私清理失败") from exc
            out = fitz.open()
            try:
                for page_index in range(doc.page_count):
                    cancellation_checkpoint()
                    if page_index in rasterized:
                        png, overlays = rasterized[page_index]
                        source_page = doc.load_page(page_index)
                        new_page = out.new_page(width=source_page.rect.width, height=source_page.rect.height)
                        new_page.insert_image(new_page.rect, stream=png)
                        for origin_x, baseline_y, fontsize, alias in overlays:
                            try:
                                new_page.insert_text(
                                    (origin_x, baseline_y),
                                    alias,
                                    fontsize=fontsize,
                                    fontname=ALIAS_FONT,
                                    color=(0.0, 0.0, 0.0),
                                    overlay=True,
                                )
                            except Exception as exc:
                                raise EngineError("扫描 PDF 代号文本写入失败") from exc
                    else:
                        out.insert_pdf(doc, from_page=page_index, to_page=page_index, links=False, annots=False)
                try:
                    out.set_metadata({})
                    out.del_xml_metadata()
                    out.scrub(
                        attached_files=True,
                        clean_pages=True,
                        embedded_files=True,
                        hidden_text=True,
                        javascript=True,
                        metadata=True,
                        redactions=True,
                        remove_links=True,
                        reset_fields=True,
                        reset_responses=True,
                        thumbnails=True,
                        xml_metadata=True,
                    )
                except Exception as exc:
                    raise EngineError("PDF 隐私清理失败") from exc
                tmp.parent.mkdir(parents=True, exist_ok=True)
                try:
                    out.save(
                        str(tmp),
                        garbage=4,
                        deflate=True,
                        clean=True,
                        encryption=fitz.PDF_ENCRYPT_NONE,
                        no_new_id=True,
                    )
                except Exception as exc:
                    raise EngineError("PDF 脱敏副本保存失败") from exc
            finally:
                out.close()
            os.replace(tmp, dest_path)
            try:
                os.chmod(dest_path, 0o600)
            except OSError:
                pass
        finally:
            doc.close()
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    @staticmethod
    def _apply_page_edits(
        page: fitz.Page,
        page_map: _PageMap,
        edits: list[RedactionEdit],
    ) -> list[tuple[fitz.Point, str, float]]:
        cursor = 0
        for edit in edits:
            if edit.start < cursor or edit.end <= edit.start or edit.end > len(page_map.text):
                raise EngineError("PDF 页面内的脱敏区间重叠或不合法")
            cursor = edit.end
        redact_rects: list[fitz.Rect] = []
        insertions: list[tuple[fitz.Point, str, float]] = []
        for edit in edits:
            groups: dict[int, list[_Char]] = {}
            for pos in range(edit.start, edit.end):
                info = page_map.chars[pos]
                if info is None:
                    if page_map.text[pos].isspace():
                        continue
                    raise EngineError("PDF 命中区间包含不可定位字符，已中止导出")
                groups.setdefault(info.line, []).append(info)
            if not groups:
                raise EngineError("PDF 命中区间没有可定位字形，已中止导出")
            first_group = True
            for line in sorted(groups):
                chars = groups[line]
                x0 = min(c.bbox[0] for c in chars)
                y0 = min(c.bbox[1] for c in chars)
                x1 = max(c.bbox[2] for c in chars)
                y1 = max(c.bbox[3] for c in chars)
                rect = fitz.Rect(x0, y0, x1, y1)
                if not rect.is_valid or rect.is_empty:
                    raise EngineError("PDF 字形矩形无效，已中止导出")
                redact_rects.append(rect)
                if first_group:
                    first = chars[0]
                    fontsize = max(4.0, min(max(c.size for c in chars) or 10.0, rect.height * 0.95))
                    try:
                        width = fitz.get_text_length(edit.alias, fontname=ALIAS_FONT, fontsize=fontsize)
                    except Exception:
                        width = float(len(edit.alias)) * fontsize
                    if width > max(rect.width, 1.0) and width > 0:
                        fontsize = max(3.0, fontsize * rect.width / width)
                    origin = fitz.Point(first.bbox[0], first.origin[1])
                    insertions.append((origin, edit.alias, fontsize))
                    first_group = False
        for rect in redact_rects:
            try:
                # fill=False：不画白色/黑色覆盖矩形，由 redaction 从内容流真正删除字形。
                page.add_redact_annot(rect, fill=False, cross_out=False)
            except Exception as exc:
                raise EngineError("PDF 脱敏注释创建失败") from exc
        return insertions

    def verify(
        self,
        source_path: Path,
        dest_path: Path,
        *,
        originals: list[str],
        expected_units: dict[str, str] | None = None,
        allowed_originals: dict[str, int] | None = None,
    ) -> None:
        source_doc = None
        try:
            doc = fitz.open(dest_path)
            source_doc = fitz.open(source_path)
        except Exception as exc:
            raise EngineError("导出 PDF 无法打开") from exc
        try:
            if doc.needs_pass or doc.is_encrypted:
                raise EngineError("导出 PDF 不应加密")
            if source_doc.page_count != doc.page_count:
                raise EngineError("导出 PDF 页数校验未通过")
            native_indices: list[int] = []
            ocr_indices: list[int] = []
            for index in range(source_doc.page_count):
                if _collect_page_map(source_doc.load_page(index)).text.strip():
                    native_indices.append(index)
                elif doc.load_page(index).get_text("text").strip() == "" or _ocr_lines_for(source_path, index):
                    ocr_indices.append(index)
            page_texts: list[str] = [doc.load_page(index).get_text("text") for index in range(doc.page_count)]
            needles = [value for value in originals if value]
            for needle in needles:
                compact = "".join(needle.split())
                for index in native_indices:
                    text = page_texts[index]
                    if needle in text:
                        raise EngineError("导出 PDF 文本校验未通过：检测到原始敏感信息残留")
                    if len(compact) >= 6 and compact in "".join(text.split()):
                        raise EngineError("导出 PDF 文本校验未通过：检测到原始敏感信息残留")
            # Scanned pages are re-rasterized, so ordinary text extraction cannot see what the
            # pixels now contain. Run the local OCR model on the export itself and assert that
            # every fully accepted original is absent from both the text layer and OCR output.
            for index in ocr_indices:
                exported_ocr_text = _ocr_text(_ocr_lines_for(dest_path, index))
                recognized = "".join(exported_ocr_text.split())
                visible_layer = "".join(page_texts[index].split())
                for needle in needles:
                    compact = "".join(needle.split())
                    if len(compact) < 3:
                        continue
                    if needle in page_texts[index] or needle in exported_ocr_text:
                        raise EngineError("导出扫描 PDF 像素校验未通过：OCR 仍识别到原始敏感信息")
                    if compact in visible_layer or compact in recognized:
                        raise EngineError("导出扫描 PDF 像素校验未通过：OCR 仍识别到原始敏感信息")
            # 原生文本页面里的嵌入位图不进入 get_text()；对导出后的实际图片对象再做
            # 本地 OCR 复检，防止“文本层干净但截图里仍可读出原文”的假通过。
            checked_images: set[int] = set()
            strict_needles = [
                value
                for value in needles
                if not allowed_originals or allowed_originals.get(value, 0) == 0
            ]
            for index in native_indices:
                if not strict_needles:
                    break
                page = doc.load_page(index)
                for info in page.get_images(full=True):
                    xref = int(info[0])
                    if xref in checked_images or len(checked_images) >= MAX_PDF_OCR_IMAGES:
                        continue
                    checked_images.add(xref)
                    cancellation_checkpoint()
                    try:
                        exported_bitmap = _load_embedded_image(doc, xref)
                        if exported_bitmap.width * exported_bitmap.height > 40_000_000:
                            raise EngineError("导出 PDF 内嵌图片超过 OCR 复检像素上限")
                        bitmap_text = _ocr_text(_ocr_pil_lines(exported_bitmap))
                    except EngineError as exc:
                        raise EngineError("导出 PDF 内嵌图片 OCR 像素复检失败") from exc
                    bitmap_compact = "".join(bitmap_text.split())
                    for needle in strict_needles:
                        if len("".join(needle.split())) < 3:
                            continue
                        if needle in bitmap_text or "".join(needle.split()) in bitmap_compact:
                            raise EngineError("导出 PDF 内嵌图片像素校验未通过：OCR 仍识别到原始敏感信息")
            try:
                raw = dest_path.read_bytes()
            except OSError as exc:
                raise EngineError("导出 PDF 底层字节校验失败：无法读取成品") from exc
            if _find_raw_residue(doc, raw, needles):
                raise EngineError("导出 PDF 底层流校验未通过：检测到原始敏感信息残留")
            # 对“同一值部分位置人工取消”的情况，原文出现次数必须恰好等于
            # 显式保留的次数：既不能少（越权改写），也不能多（残留已接受的命中）。
            if allowed_originals:
                # Partial-retention decisions are checked against pages that still have a native
                # text layer. Pure raster pages intentionally carry no inherited OCR layer.
                compact_pages = ["".join(page_texts[index].split()) for index in native_indices]
                for value, allowed in allowed_originals.items():
                    compact = "".join(value.split())
                    if not compact:
                        continue
                    actual = sum(text.count(compact) for text in compact_pages)
                    if actual != allowed:
                        raise EngineError("导出 PDF 文本校验未通过：保留的原文数量与审阅决定不一致")
            if doc.embfile_count():
                raise EngineError("导出 PDF 仍含嵌入附件")
            metadata = doc.metadata or {}
            # PyMuPDF 总是把格式/加密状态放在 metadata 中；它们不是文档作者信息。
            metadata_keys = (
                "title",
                "author",
                "subject",
                "keywords",
                "creator",
                "producer",
                "creationDate",
                "modDate",
                "trapped",
            )
            if any((metadata.get(key) or "").strip() for key in metadata_keys) or doc.get_xml_metadata().strip():
                raise EngineError("导出 PDF 仍含文档元数据")
        finally:
            doc.close()
            if source_doc is not None:
                source_doc.close()
