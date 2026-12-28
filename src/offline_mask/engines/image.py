"""本地位图脱敏：OCR 定位文字 → 覆盖实际像素 → 重新编码并剥离元数据。

仅使用本机 Pillow 与本地 RapidOCR；不调用网络服务。输出为重新合成的 RGB 位图，
不复用原始像素块、EXIF/IPTC/XMP、缩略图或旧色彩配置。
"""
from __future__ import annotations

import hashlib
import io
import os
import tempfile
import threading
import warnings
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont

from ..domain.contracts import Extraction, Unit
from ..domain.task_control import checkpoint as cancellation_checkpoint
from .base import EngineError, RedactionEdit


IMAGE_FORMATS = ("png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp", "gif")
MAX_IMAGE_PIXELS = 40_000_000
MAX_IMAGE_FRAMES = 100
_FILL = (23, 31, 43)
_TEXT = (255, 255, 255)
# OCR 是一份文档中较慢的步骤：PDF 导入、导出复检与扫描件审查常会对同一像素重复识别。
# 仅缓存由当前 RGB 像素内容决定的识别结果（不按文件名缓存），容量有界且不落盘；
# 返回副本，避免调用方修改列表时污染缓存。
_OCR_CACHE_MAX = 48
_OCR_CACHE_LOCK = threading.Lock()
_OCR_LINES_CACHE: "OrderedDict[tuple[str, tuple[int, int], bytes], tuple[_OcrLine, ...]]" = OrderedDict()
# Pillow 把 TIFF 的技术性基线标签也通过 getexif() 暴露；它们是解码像素所必需的布局字段，
# 不是作者/设备/描述等隐私元数据。只允许重新编码器自身写出的这些基线标签。
_TIFF_STRUCTURAL_TAGS = {
    254, 255, 256, 257, 258, 259, 262, 263, 264, 265, 266, 273, 274, 277, 278, 279,
    280, 281, 282, 283, 284, 285, 286, 287, 292, 293, 296, 297, 301, 317, 318, 319,
    320, 321, 322, 323, 324, 325, 326, 327, 328, 329, 330, 331, 332, 333, 334, 336,
    337, 338, 339, 340, 341, 347, 512, 513, 514, 515, 517, 519, 520, 521, 529, 530,
    531, 532, 559, 34017, 34018, 34019, 34020, 34021, 34022, 34023, 34024,
}


@dataclass(frozen=True)
class _OcrLine:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


def _ocr_engine():
    try:
        from .pdf import _rapidocr_engine

        return _rapidocr_engine()
    except Exception:
        return None


def _ocr_engine_label() -> str:
    from .pdf import _ocr_engine_label as pdf_ocr_engine_label

    return pdf_ocr_engine_label()


def _clear_ocr_lines_cache() -> None:
    """清空进程内 OCR 结果缓存；测试和显式释放内存时使用。"""

    with _OCR_CACHE_LOCK:
        _OCR_LINES_CACHE.clear()


def _open_image(path: Path) -> Image.Image:
    try:
        return Image.open(path)
    except Exception as exc:
        raise EngineError("图片无法打开或格式损坏") from exc


def _read_frames(path: Path) -> tuple[list[Image.Image], list[int]]:
    """完整解码为全新 RGB 帧，透明区域合成到白底；限制总像素与帧数。"""

    frames: list[Image.Image] = []
    durations: list[int] = []
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with _open_image(path) as source:
                count = int(getattr(source, "n_frames", 1))
                if count < 1 or count > MAX_IMAGE_FRAMES:
                    raise EngineError(f"图片帧数超过本地上限（{MAX_IMAGE_FRAMES}）")
                total_pixels = 0
                for index in range(count):
                    source.seek(index)
                    source.load()
                    width, height = source.size
                    total_pixels += width * height
                    if total_pixels > MAX_IMAGE_PIXELS:
                        raise EngineError(f"图片总像素超过本地上限（{MAX_IMAGE_PIXELS}）")
                    rgba = source.convert("RGBA")
                    background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                    frames.append(Image.alpha_composite(background, rgba).convert("RGB"))
                    durations.append(max(20, int(source.info.get("duration", 100) or 100)))
    except EngineError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise EngineError("图片像素规模过大，已中止解码") from exc
    except Exception as exc:
        raise EngineError("图片解码失败或文件已损坏") from exc
    if not frames:
        raise EngineError("图片没有可读取的帧")
    return frames, durations


def _ocr_lines(image: Image.Image) -> list[_OcrLine]:
    cancellation_checkpoint()
    engine = _ocr_engine()
    if engine is None:
        return []
    palette = bytes(image.getpalette() or ()) if image.mode == "P" else b""
    key = (
        image.mode,
        image.size,
        hashlib.blake2b(image.tobytes() + palette, digest_size=24).digest(),
    )
    with _OCR_CACHE_LOCK:
        cached = _OCR_LINES_CACHE.get(key)
        if cached is not None:
            _OCR_LINES_CACHE.move_to_end(key)
    if cached is not None:
        cancellation_checkpoint()
        return list(cached)
    import numpy as np

    try:
        # 复用 PDF OCR 的全局锁，避免多线程同时驱动同一个本地 ONNX 会话。
        from .pdf import _OCR_LOCK

        with _OCR_LOCK:
            result, _elapsed = engine(np.asarray(image))
    except Exception as exc:
        raise EngineError("图片本地 OCR 识别失败") from exc
    lines: list[_OcrLine] = []
    for item in result or []:
        cancellation_checkpoint()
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
    # 同一视觉行常被 OCR 拆成多个框（例如原文标签与重绘后的代号）；按检测框垂直中心聚类，
    # 行内严格从左到右，避免较高的代号框因 y0 更小而跳到标签前面。
    lines.sort(key=lambda line: ((line.y0 + line.y1) / 2, line.x0))
    rows: list[tuple[float, float, list[_OcrLine]]] = []
    for line in lines:
        center = (line.y0 + line.y1) / 2
        height = max(8.0, line.y1 - line.y0)
        matched = False
        if rows:
            row_center, row_height, members = rows[-1]
            if abs(center - row_center) <= max(6.0, 0.45 * min(height, row_height)):
                members.append(line)
                newest_height = max(8.0, line.y1 - line.y0)
                # 按框数更新均值，保证同一行的多个框不会因高度不同被拆分。
                rows[-1] = (
                    (row_center * (len(members) - 1) + center) / len(members),
                    min(row_height, newest_height),
                    members,
                )
                matched = True
        if not matched:
            rows.append((center, height, [line]))
    ordered: list[_OcrLine] = []
    for _center, _height, members in rows:
        ordered.extend(sorted(members, key=lambda line: line.x0))
    frozen = tuple(ordered)
    with _OCR_CACHE_LOCK:
        _OCR_LINES_CACHE[key] = frozen
        _OCR_LINES_CACHE.move_to_end(key)
        while len(_OCR_LINES_CACHE) > _OCR_CACHE_MAX:
            _OCR_LINES_CACHE.popitem(last=False)
    cancellation_checkpoint()
    return list(frozen)


EMBEDDED_BITMAP_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp")


def ocr_embedded_media(data: bytes, name: str, *, max_frames: int = 32) -> list[tuple[int, str]]:
    """OCR bitmap bytes from Office packages with the same cached, local-only OCR path.

    Returns ``(frame_number, line_text)`` pairs. Unsupported formats return an empty list;
    a recognised bitmap that fails decoding raises EngineError.
    """

    suffix = Path(name).suffix.lower()
    if suffix not in EMBEDDED_BITMAP_SUFFIXES:
        return []
    handle, temp_name = tempfile.mkstemp(prefix="offline-mask-embedded-", suffix=suffix)
    os.close(handle)
    temp = Path(temp_name)
    try:
        temp.write_bytes(data)
        frames, _durations = _read_frames(temp)
        output: list[tuple[int, str]] = []
        for index, frame in enumerate(frames[:max_frames], start=1):
            cancellation_checkpoint()
            for line in _ocr_lines(frame):
                if line.text.strip():
                    output.append((index, line.text.strip()))
        return output
    finally:
        temp.unlink(missing_ok=True)


def redact_embedded_bitmap(
    data: bytes,
    name: str,
    edits_by_frame: dict[int, list[RedactionEdit]],
) -> bytes:
    """Re-encode one Office bitmap with OCR-located pixel cover-ups.

    Only raster formats supported by the local OCR pipeline are accepted. The
    returned bytes are a newly encoded RGB image (all original metadata and
    compression residue are discarded), so Office packages can keep the image
    in place without retaining the original bitmap payload.
    """

    suffix = Path(name).suffix.lower()
    if suffix not in EMBEDDED_BITMAP_SUFFIXES:
        raise EngineError("仅支持对本地 OCR 可解码的位图启用原位擦除")
    pil_format = {"jpg": "JPEG", "jpeg": "JPEG", "tif": "TIFF", "tiff": "TIFF"}.get(
        suffix.lstrip("."), suffix.lstrip(".").upper()
    )
    handle, temp_name = tempfile.mkstemp(prefix="offline-mask-embedded-", suffix=suffix)
    os.close(handle)
    temp = Path(temp_name)
    try:
        temp.write_bytes(data)
        frames, durations = _read_frames(temp)
        unknown = set(edits_by_frame) - set(range(1, len(frames) + 1))
        if unknown:
            raise EngineError("内嵌图片脱敏计划包含未知帧")
        rendered: list[Image.Image] = []
        for index, frame in enumerate(frames):
            cancellation_checkpoint()
            edits = sorted(edits_by_frame.get(index + 1, []), key=lambda edit: (edit.start, edit.end))
            lines = []
            if edits:
                lines = _ocr_lines(frame)
                total = len("\n".join(line.text for line in lines))
                cursor = 0
                for edit in edits:
                    if edit.start < cursor or edit.end <= edit.start or edit.end > total:
                        raise EngineError("内嵌图片脱敏区间重叠或超出 OCR 文本范围")
                    cursor = edit.end
            rendered.append(_paint_frame(frame, lines, edits))
        buffer = io.BytesIO()
        options: dict = {}
        if pil_format == "JPEG":
            options.update(quality=95, subsampling=0, optimize=True)
        elif pil_format == "TIFF":
            options.update(compression="tiff_lzw")
        if len(rendered) > 1:
            if pil_format not in {"GIF", "WEBP", "TIFF"}:
                raise EngineError("该多帧位图格式不支持内嵌原位重编码")
            options.update(
                save_all=True,
                append_images=rendered[1:],
                duration=durations,
                loop=0,
                disposal=2,
            )
        rendered[0].save(buffer, format=pil_format, **options)
        return buffer.getvalue()
    except EngineError:
        raise
    except Exception as exc:
        raise EngineError("内嵌位图重编码失败") from exc
    finally:
        temp.unlink(missing_ok=True)


def _weighted_x(text: str, pos: int, x0: float, x1: float) -> float:
    weights = [1.0 if ord(ch) > 0x2E7F else 0.56 for ch in text]
    total = sum(weights) or 1.0
    before = sum(weights[: max(0, min(pos, len(weights)))])
    return x0 + (x1 - x0) * before / total


def _font(size: int):
    candidates = (
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    )
    for candidate in candidates:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=max(8, size))
            except Exception:
                continue
    return ImageFont.load_default()


def _paint_frame(image: Image.Image, lines: list[_OcrLine], edits: Iterable[RedactionEdit]) -> Image.Image:
    cancellation_checkpoint()
    """用不透明像素覆盖并重写代号；每条 edit 仅在第一段相交行写入一次代号。"""

    if not edits:
        return image.copy()
    width, height = image.size
    draw = ImageDraw.Draw(image)
    line_ranges: list[tuple[int, int, _OcrLine]] = []
    cursor = 0
    for line in lines:
        end = cursor + len(line.text)
        line_ranges.append((cursor, end, line))
        cursor = end + 1  # "\n".join(lines)
    placements: list[tuple[tuple[int, int, int, int], str]] = []
    for edit in edits:
        if edit.start < 0 or edit.end <= edit.start:
            raise EngineError("图片脱敏区间不合法")
        first = True
        for line_start, line_end, line in line_ranges:
            left = max(edit.start, line_start)
            right = min(edit.end, line_end)
            if right <= left:
                continue
            local_left = left - line_start
            local_right = right - line_start
            x0 = _weighted_x(line.text, local_left, line.x0, line.x1)
            x1 = _weighted_x(line.text, local_right, line.x0, line.x1)
            if x1 <= x0:
                continue
            # OCR 检测框常常只包住字形主体；用随行高增长的安全边距覆盖抗锯齿边缘、
            # 下伸笔画与位于框外的数字。先画完所有擦除块再写代号，避免相邻命中互相擦掉代号。
            line_height = max(8.0, line.y1 - line.y0)
            pad_x = max(4, int(line_height * 0.18) + 1)
            pad_y = max(5, int(line_height * 0.34) + 1)
            rect = (
                max(0, int(x0) - pad_x),
                max(0, int(line.y0) - pad_y),
                min(width, int(x1) + pad_x + 1),
                min(height, int(line.y1) + pad_y + 1),
            )
            if rect[2] <= rect[0] or rect[3] <= rect[1]:
                continue
            # 直接把采样像素改为不透明填充色；输出为新图，不复用原压缩块。
            draw.rectangle(rect, fill=_FILL)
            if first and edit.alias:
                first = False
                placements.append((rect, edit.alias))
    for rect, alias in placements:
        box_w = rect[2] - rect[0]
        box_h = rect[3] - rect[1]
        size = max(8, int(box_h * 0.68))
        for _ in range(5):
            try:
                font = _font(size)
                bbox = draw.textbbox((0, 0), alias, font=font)
                text_w = bbox[2] - bbox[0]
                if text_w <= box_w - 4 or size <= 8:
                    break
                size = max(8, int(size * max(0.3, (box_w - 4) / max(text_w, 1))))
            except Exception:
                font = None
                break
        if font is not None:
            for _ in range(4):
                try:
                    bbox = draw.textbbox((0, 0), alias, font=font)
                    tx = rect[0] + max(2, (box_w - (bbox[2] - bbox[0])) // 2)
                    ty = rect[1] + max(1, (box_h - (bbox[3] - bbox[1])) // 2 - bbox[1])
                    draw.text((tx, ty), alias, font=font, fill=_TEXT)
                    break
                except Exception:
                    # 字体不含部分字形时仍保留实心擦除块；安全边界不依赖文字可读性。
                    break
    return image


class ImageEngine:
    formats = IMAGE_FORMATS

    def __init__(self, fmt: str):
        self.fmt = fmt.lower()
        self.name = f"image-{self.fmt}-ocr-v1"

    def extract(self, path: Path, *, display_name: str = "") -> Extraction:
        cancellation_checkpoint()
        frames, _durations = _read_frames(path)
        engine_available = _ocr_engine() is not None
        units: list[Unit] = []
        warnings_out: list[str] = []
        multi = len(frames) > 1
        for index, frame in enumerate(frames):
            cancellation_checkpoint()
            try:
                lines = _ocr_lines(frame)
            except EngineError:
                lines = []
            if not lines:
                continue
            units.append(
                Unit(
                    id=f"img:{index + 1:04d}",
                    kind="image_ocr_text",
                    label=(f"第 {index + 1} 帧 OCR 文本（本地识别）" if multi else "图片 OCR 文本（本地识别）"),
                    text="\n".join(line.text for line in lines),
                )
            )
        if not engine_available:
            warnings_out.append("本机 RapidOCR 不可用，图片内文字未识别；可继续人工查看，但无法保证图片内敏感内容已被覆盖。")
        elif not units:
            warnings_out.append("图片本地 OCR 未识别到文字；可能为纯图形、空白或清晰度不足，导出不会自动擦除未定位的图形。")
        else:
            warnings_out.append("图片经本地 OCR 定位后覆盖真实像素并重新编码为 RGB，清除 EXIF/IPTC/XMP/缩略图；复杂背景、遮挡、旋转、手写或漏识文字仍需人工复核。")
        warnings_out.append(f"含 {len(frames)} 帧；输出为重新编码的 .{self.fmt} 位图，不保留原始压缩像素块、透明通道或元数据。")
        return Extraction(
            format=self.fmt,
            adapter=self.name,
            units=units,
            warnings=warnings_out,
            coverage={
                "textExtraction": bool(units),
                "imageOcr": bool(units),
                "ocrEngine": _ocr_engine_label() if engine_available else "unavailable",
                "frames": len(frames),
                "width": frames[0].width,
                "height": frames[0].height,
            },
        )

    def render(self, source: Path, dest: Path, *, edits_by_unit: dict[str, list[RedactionEdit]]) -> None:
        cancellation_checkpoint()
        frames, durations = _read_frames(source)
        expected_ids = {f"img:{index + 1:04d}" for index in range(len(frames))}
        unknown = set(edits_by_unit) - expected_ids
        if unknown:
            raise EngineError("图片脱敏计划包含未知帧")
        rendered: list[Image.Image] = []
        for index, frame in enumerate(frames):
            cancellation_checkpoint()
            unit_id = f"img:{index + 1:04d}"
            edits = sorted(edits_by_unit.get(unit_id, []), key=lambda edit: (edit.start, edit.end))
            if edits:
                lines = _ocr_lines(frame)
                cursor = 0
                total = len("\n".join(line.text for line in lines))
                for edit in edits:
                    if edit.start < cursor or edit.end > total:
                        raise EngineError("图片脱敏区间重叠或超出 OCR 文本范围")
                    cursor = edit.end
            else:
                lines = []
            rendered.append(_paint_frame(frame, lines, edits))
        dest.parent.mkdir(parents=True, exist_ok=True)
        fmt = dest.suffix.lower().lstrip(".")
        pil_format = {"jpg": "JPEG", "jpeg": "JPEG", "tif": "TIFF", "tiff": "TIFF"}.get(fmt, fmt.upper())
        tmp = dest.with_name(dest.name + ".tmp")
        try:
            options: dict = {}
            if pil_format == "JPEG":
                options.update(quality=95, subsampling=0, optimize=True)
            elif pil_format == "TIFF":
                options.update(compression="tiff_lzw")
            if len(rendered) > 1:
                options.update(
                    save_all=True,
                    append_images=rendered[1:],
                    duration=durations,
                    loop=0,
                    disposal=2,
                )
            # 不传 exif/icc_profile/pnginfo/xmp：重新编码时剥离所有旁路元数据。
            rendered[0].save(tmp, format=pil_format, **options)
            os.replace(tmp, dest)
            try:
                os.chmod(dest, 0o600)
            except OSError:
                pass
        except Exception as exc:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            if isinstance(exc, EngineError):
                raise
            raise EngineError("图片脱敏副本保存失败") from exc

    def verify(
        self,
        source: Path,
        dest: Path,
        *,
        originals: list[str],
        expected_units: dict[str, str] | None = None,
        allowed_originals: dict[str, int] | None = None,
    ) -> None:
        source_frames, _ = _read_frames(source)
        dest_frames, _ = _read_frames(dest)
        if len(source_frames) != len(dest_frames):
            raise EngineError("图片导出帧数校验未通过")
        if source_frames[0].size != dest_frames[0].size:
            raise EngineError("图片导出尺寸校验未通过")
        with _open_image(dest) as reopened:
            if reopened.info.get("exif") or reopened.info.get("xmp") or reopened.info.get("icc_profile"):
                raise EngineError("图片导出仍含旁路元数据")
            try:
                exif_keys = set(reopened.getexif().keys())
                if reopened.format == "TIFF":
                    metadata_keys = exif_keys - _TIFF_STRUCTURAL_TAGS
                else:
                    metadata_keys = exif_keys
                if metadata_keys:
                    raise EngineError("图片导出仍含 EXIF 元数据")
            except EngineError:
                raise
            except Exception:
                pass
        strict = [value for value in originals if value and value not in (expected_units or {}).values()]
        # 只有确需检查原文残留且存在脱敏命中时才运行二次 OCR；无命中的图片只清理元数据。
        if not strict:
            return
        if _ocr_engine() is None:
            raise EngineError("图片导出复检需要本地 OCR，但 RapidOCR 当前不可用")
        visible = "\n".join((expected_units or {}).values())
        compact_visible = "".join(visible.split())
        for frame in dest_frames:
            ocr_text = "\n".join(line.text for line in _ocr_lines(frame))
            compact = "".join(ocr_text.split())
            for original in strict:
                needle = "".join(original.split())
                if needle and needle in compact and needle not in compact_visible:
                    raise EngineError("导出图片重新 OCR 后仍检测到原始敏感值")
