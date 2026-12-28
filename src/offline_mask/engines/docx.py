from __future__ import annotations

import posixpath
import re
from pathlib import Path

from lxml import etree

from ..domain.contracts import Extraction, Unit
from ..domain.task_control import checkpoint as cancellation_checkpoint
from .image import EMBEDDED_BITMAP_SUFFIXES, ocr_embedded_media, redact_embedded_bitmap
from .base import (
    EngineError,
    RedactionEdit,
    apply_text_edits,
    filter_relationship_entries,
    nonvisible_originals,
    read_zip_entries,
    rels_name_for,
    rels_source_part,
    resolve_rel_target,
    safe_parse_xml,
    serialize_xml,
    trim_content_types,
    write_deterministic_zip,
)


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
XML_NS = "http://www.w3.org/XML/1998/namespace"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"w": W_NS, "mc": MC_NS}

STORY_RE = re.compile(r"^word/(?:header\d*|footer\d*|footnotes|endnotes)\.xml$")
BASE_PARTS = (
    "[Content_Types].xml",
    "_rels/.rels",
    "word/document.xml",
    "word/styles.xml",
    "word/theme/theme1.xml",
    "word/settings.xml",
    "word/fontTable.xml",
    "word/webSettings.xml",
    "word/numbering.xml",
)

_REMOVE_LOCAL = {
    "del",
    "moveFrom",
    "delText",
    "instrText",
    "delInstrText",
    "fldChar",
    "fldData",
    "commentRangeStart",
    "commentRangeEnd",
    "commentReference",
    "annotationRef",
    "drawing",
    "pict",
    "object",
    "txbxContent",
    "AlternateContent",
    "bookmarkStart",
    "bookmarkEnd",
    "proofErr",
    "permStart",
    "permEnd",
    "moveFromRangeStart",
    "moveFromRangeEnd",
    "moveToRangeStart",
    "moveToRangeEnd",
    "subDoc",
    "altChunk",
    "control",
}
_UNWRAP_LOCAL = {"hyperlink", "fldSimple", "ins", "moveTo", "smartTag", "customXml"}
_STORY_SKIP_ANCESTORS = {
    "drawing",
    "pict",
    "object",
    "txbxContent",
    "AlternateContent",
    "del",
    "moveFrom",
}
_SETTINGS_REMOVE = {
    "attachedTemplate",
    "saveThroughXslt",
    "docVars",
    "mailMerge",
    "rsids",
    "trackRevisions",
    "wvXml",
    "rootEnvelope",
}


def _w(local: str) -> str:
    return f"{{{W_NS}}}{local}"


def _local_and_ns(tag: object) -> tuple[str, str]:
    if not isinstance(tag, str):
        return "", ""
    q = etree.QName(tag)
    return q.localname, q.namespace or ""


def _hidden_from_paragraph(node: etree._Element, paragraph: etree._Element) -> bool:
    """嵌套文本（文本框段落）及已删除/绘图分支不属于当前可见段落。"""

    parent = node.getparent()
    while parent is not None and parent is not paragraph:
        local, ns = _local_and_ns(parent.tag)
        if local == "p":
            return True
        if ns in (W_NS, MC_NS) and local in _STORY_SKIP_ANCESTORS:
            return True
        parent = parent.getparent()
    return False


def _paragraph_tokens(paragraph: etree._Element):
    for node in paragraph.iter():
        if node is paragraph:
            continue
        local, ns = _local_and_ns(node.tag)
        if ns != W_NS:
            continue
        if local == "t":
            if _hidden_from_paragraph(node, paragraph):
                continue
            yield node, node.text or ""
        elif local == "tab":
            if _hidden_from_paragraph(node, paragraph):
                continue
            yield None, "\t"
        elif local in ("br", "cr"):
            if _hidden_from_paragraph(node, paragraph):
                continue
            yield None, "\n"


def _paragraph_text(paragraph: etree._Element) -> str:
    return "".join(piece for _, piece in _paragraph_tokens(paragraph))


def _paragraph_segments(paragraph: etree._Element) -> list[tuple[etree._Element, int, int]]:
    segments: list[tuple[etree._Element, int, int]] = []
    offset = 0
    for node, piece in _paragraph_tokens(paragraph):
        start = offset
        offset += len(piece)
        if node is not None and piece:
            segments.append((node, start, offset))
    return segments


def _top_level_paragraphs(root: etree._Element) -> list[etree._Element]:
    return root.xpath(".//w:p[not(ancestor::w:p)]", namespaces=NS)


def _story_category(part_name: str) -> str:
    base = posixpath.basename(part_name)
    if base == "document.xml":
        return "正文"
    if base.startswith("header"):
        return "页眉"
    if base.startswith("footer"):
        return "页脚"
    if base == "footnotes.xml":
        return "脚注"
    if base == "endnotes.xml":
        return "尾注"
    return "正文"


def _paragraph_label(paragraph: etree._Element, part_name: str, ordinal: int) -> str:
    category = _story_category(part_name)
    in_cell = bool(paragraph.xpath("ancestor::w:tc", namespaces=NS))
    where = "表格" if in_cell else category
    return f"{where} · 段落 {ordinal}"


def _table_meta(paragraph: etree._Element, part_name: str) -> dict[str, object]:
    """返回段落在表格中的稳定坐标；非表格段落只记录所属部件。"""
    tables = paragraph.xpath("ancestor::w:tbl", namespaces=NS)
    if not tables:
        return {"story": part_name}
    table = tables[-1]
    table_ordinal = int(table.xpath("count(preceding::w:tbl)", namespaces=NS)) + 1
    rows = paragraph.xpath("ancestor::w:tr", namespaces=NS)
    cols = paragraph.xpath("ancestor::w:tc", namespaces=NS)
    row_index = len(rows[-1].xpath("preceding-sibling::w:tr", namespaces=NS)) if rows else -1
    col_index = len(cols[-1].xpath("preceding-sibling::w:tc", namespaces=NS)) if cols else -1
    return {
        "story": part_name,
        "table_id": f"{part_name}:tbl{table_ordinal}",
        "row": row_index,
        "col": col_index,
    }


def _kept_parts(entries: dict[str, bytes]) -> set[str]:
    kept: set[str] = set()
    for name in BASE_PARTS:
        if name in entries:
            kept.add(name)
    for name in entries:
        if STORY_RE.match(name):
            kept.add(name)
    for name in list(entries):
        if not name.endswith(".rels"):
            continue
        source = rels_source_part(name)
        if source == "" or source in kept:
            kept.add(name)
    return kept


class DocxEngine:
    name = "docx-ooxml"
    format = "docx"

    def extract(self, path: Path, *, display_name: str = "") -> Extraction:
        entries = read_zip_entries(path)
        if "word/document.xml" not in entries or "[Content_Types].xml" not in entries:
            raise EngineError("DOCX 缺少 word/document.xml，不是有效的 Word 文档")
        if "word/vbaProject.bin" in entries:
            raise EngineError("检测到含宏的 DOCX，P0 仅接受普通 DOCX")
        kept = _kept_parts(entries)
        units: list[Unit] = []
        warnings: list[str] = []
        stories: list[str] = []
        unit_seq = 0
        for part_name in sorted(kept):
            if part_name != "word/document.xml" and not STORY_RE.match(part_name):
                continue
            root = safe_parse_xml(entries[part_name], what=f"Word 正文部件 {part_name}")
            stories.append(part_name)
            ordinal = 0
            for paragraph in _top_level_paragraphs(root):
                text = _paragraph_text(paragraph)
                if not text:
                    continue
                ordinal += 1
                unit_seq += 1
                units.append(
                    Unit(
                        id=f"u{unit_seq:04d}",
                        kind="docx_paragraph",
                        label=_paragraph_label(paragraph, part_name, ordinal),
                        text=text,
                        meta=_table_meta(paragraph, part_name),
                    )
                )
        media_parts = sorted(name for name in entries if name.startswith("word/media/"))
        ocr_units = 0
        ocr_errors: list[str] = []
        for part_name in media_parts[:64]:
            cancellation_checkpoint()
            if Path(part_name).suffix.lower() not in EMBEDDED_BITMAP_SUFFIXES:
                continue
            try:
                lines = ocr_embedded_media(entries[part_name], part_name)
            except EngineError:
                ocr_errors.append(part_name)
                continue
            for frame, text in lines:
                unit_seq += 1
                ocr_units += 1
                units.append(Unit(
                    id=f"u{unit_seq:04d}", kind="docx_embedded_image_ocr",
                    label=f"内嵌图片 {posixpath.basename(part_name)} · 第 {frame} 帧 OCR（导出移除载体）",
                    text=text,
                    meta={"removedOnExport": True, "mediaPart": part_name, "frame": frame},
                ))
        document_xml = entries["word/document.xml"]
        if b"txbxContent" in document_xml or b"AlternateContent" in document_xml:
            warnings.append("文档含文本框、形状或兼容内容；导出时会移除这些载体，相关内容不会进入脱敏副本。")
        if b"<w:del " in document_xml or b"<w:moveFrom" in document_xml or b"<w:ins " in document_xml:
            warnings.append("文档含修订记录；导出副本会保留可见内容并移除修订历史和批注。")
        if any(name.startswith("word/comments") for name in entries):
            warnings.append("文档含批注；批注不在命中列表中，导出时会整部件移除。")
        if media_parts:
            warnings.append(
                f"文档含 {len(media_parts)} 个图片/媒体部件；已对其中位图（最多 64 个）做本地 OCR，可参与识别与人工审阅，"
                "导出时会移除全部媒体；矢量图/EMF/SVG/音视频不做 OCR。"
            )
        if ocr_errors:
            warnings.append("部分内嵌位图无法解码，未纳入 OCR：" + "、".join(ocr_errors[:5]))
        if any(name.startswith("word/embeddings/") for name in entries):
            warnings.append("文档含嵌入对象，P0 不解析其内容；导出时会移除嵌入对象。")
        external = False
        for name, data in entries.items():
            if name.endswith(".rels") and (b'TargetMode="External"' in data or b'TargetMode="external"' in data):
                external = True
                break
        if external:
            warnings.append("文档含外部关系或模板链接；导出时会移除所有外链关系。")
        if not units:
            warnings.append("未从文档可见正文中提取到文本。")
        return Extraction(
            format="docx",
            adapter=self.name,
            units=units,
            warnings=warnings,
            coverage={
                "textExtraction": True,
                "imageOcr": True,
                "imageOcrUnits": ocr_units,
                "stories": stories,
                "partCount": len(entries),
            },
        )

    def render(
        self,
        source_path: Path,
        dest_path: Path,
        *,
        edits_by_unit: dict[str, list[RedactionEdit]],
        media_policy: str = "strip",
        unit_meta: dict[str, dict] | None = None,
    ) -> None:
        cancellation_checkpoint()
        entries = read_zip_entries(source_path)
        if "word/document.xml" not in entries or "[Content_Types].xml" not in entries:
            raise EngineError("DOCX 缺少 word/document.xml")
        if "word/vbaProject.bin" in entries:
            raise EngineError("含宏的 DOCX 不进入导出")
        kept = _kept_parts(entries)
        redacted_media: dict[str, bytes] = {}
        if media_policy == "redact":
            if unit_meta is None:
                unit_meta = {unit.id: unit.meta for unit in self.extract(source_path).units}
            embedded_meta = {
                unit_id: meta for unit_id, meta in unit_meta.items()
                if isinstance(meta, dict) and meta.get("removedOnExport") and str(meta.get("mediaPart", "")).startswith("word/media/")
            }
            for part_name in sorted({str(meta["mediaPart"]) for meta in embedded_meta.values()}):
                if part_name not in entries or Path(part_name).suffix.lower() not in EMBEDDED_BITMAP_SUFFIXES:
                    continue
                frame_edits: dict[int, list[RedactionEdit]] = {}
                for unit_id, edits in edits_by_unit.items():
                    meta = embedded_meta.get(unit_id)
                    if meta is None or meta.get("mediaPart") != part_name:
                        continue
                    if edits:
                        frame_edits.setdefault(int(meta.get("frame", 1)), []).extend(edits)
                redacted_media[part_name] = redact_embedded_bitmap(entries[part_name], part_name, frame_edits)
            kept.update(redacted_media)
        output: dict[str, bytes] = {}
        unit_seq = 0
        for part_name in sorted(kept):
            cancellation_checkpoint()
            if not (part_name == "word/document.xml" or STORY_RE.match(part_name)):
                continue
            root = safe_parse_xml(entries[part_name], what=f"Word 正文部件 {part_name}")
            approved_drawings: set[int] = set()
            if media_policy == "redact" and redacted_media:
                rel_name = rels_name_for(part_name)
                rel_targets: dict[str, str] = {}
                if rel_name in entries:
                    rel_root = safe_parse_xml(entries[rel_name], what=f"Word 关系部件 {rel_name}")
                    for rel in rel_root:
                        if (rel.get("TargetMode") or "").lower() == "external":
                            continue
                        target = resolve_rel_target(rel_name, rel.get("Target") or "")
                        rel_targets[rel.get("Id", "")] = target
                for drawing in root.iter(_w("drawing")):
                    if _safe_redacted_drawing(drawing, rel_targets, set(redacted_media)):
                        approved_drawings.add(id(drawing))
            for paragraph in _top_level_paragraphs(root):
                cancellation_checkpoint()
                text = _paragraph_text(paragraph)
                if not text:
                    continue
                unit_seq += 1
                unit_id = f"u{unit_seq:04d}"
                edits = edits_by_unit.get(unit_id, [])
                if edits:
                    _apply_edits_to_paragraph(paragraph, edits)
            _sanitize_story(root, approved_drawings)
            output[part_name] = serialize_xml(root)

        for name in sorted(kept):
            cancellation_checkpoint()
            if name in output:
                continue
            if name.endswith(".rels"):
                continue
            if name == "[Content_Types].xml":
                continue
            data = redacted_media.get(name, entries[name])
            if name == "word/settings.xml":
                root = safe_parse_xml(data, what="Word 设置部件")
                for child in list(root):
                    local, ns = _local_and_ns(child.tag)
                    if ns == W_NS and local in _SETTINGS_REMOVE:
                        root.remove(child)
                data = serialize_xml(root)
            output[name] = data

        rels_input = {name: entries[name] for name in kept if name.endswith(".rels")}
        output.update(filter_relationship_entries(rels_input, rel_ns=REL_NS, kept_parts=kept))
        output["[Content_Types].xml"] = trim_content_types(
            entries["[Content_Types].xml"], content_types_ns=CT_NS, kept_parts=set(output) | kept
        )
        write_deterministic_zip(dest_path, output)

    def verify(
        self,
        source_path: Path,
        dest_path: Path,
        *,
        originals: list[str],
        expected_units: dict[str, str] | None = None,
        allowed_originals: dict[str, int] | None = None,
        media_policy: str = "strip",
    ) -> None:
        from .base import validate_zip

        validate_zip(dest_path)
        source_entries = read_zip_entries(source_path)
        dest_entries = read_zip_entries(dest_path)
        if "word/document.xml" not in dest_entries:
            raise EngineError("导出 DOCX 缺少正文部件")
        # 导出包不允许携带链接、媒体、嵌入对象、宏或批注。
        for name in dest_entries:
            low = name.lower()
            allowed_bitmap = (
                media_policy == "redact"
                and low.startswith("word/media/")
                and Path(low).suffix in EMBEDDED_BITMAP_SUFFIXES
            )
            if allowed_bitmap:
                continue
            if low.startswith(("word/media/", "word/embeddings/")) or "vbaproject" in low or low.startswith("word/comments"):
                raise EngineError("导出 DOCX 仍包含不允许的载体")
            if name.endswith(".rels"):
                root = safe_parse_xml(dest_entries[name], what="DOCX 关系")
                for rel in root:
                    if (rel.get("TargetMode") or "").lower() == "external":
                        raise EngineError("导出 DOCX 仍包含外部关系")
        if "word/vbaProject.bin" in dest_entries:
            raise EngineError("导出 DOCX 仍包含宏")
        # Values explicitly preserved in the approved visible text are checked
        # by exact unit equality (and rejection counts) below. Strict XML scanning
        # covers values that the review plan removes completely.
        original_leaks = _scan_xml_leaks(dest_entries, nonvisible_originals(originals, expected_units))
        if original_leaks:
            raise EngineError("导出 DOCX 文本校验未通过：检测到原始敏感信息残留")
        actual_units: dict[str, str] | None = None
        extracted_dest = None
        if expected_units is not None or allowed_originals:
            extracted_dest = self.extract(dest_path)
            actual_units = {unit.id: unit.text for unit in extracted_dest.units if not unit.meta.get("removedOnExport")}
            if expected_units is not None and actual_units != expected_units:
                raise EngineError("导出 DOCX 文本校验未通过：正文与脱敏计划不一致")
        # 同一值只有部分位置被取消时，按实际可见段落核对保留次数；
        # 这样既允许用户明确保留的那一处原文，又能发现其他已采用位置残留或误改。
        if allowed_originals and actual_units is not None:
            for value, allowed in allowed_originals.items():
                actual = sum(unit.text.count(value) for unit in extracted_dest.units)
                if actual != allowed:
                    raise EngineError("导出 DOCX 文本校验未通过：保留的原文数量与审阅决定不一致")
        if media_policy == "redact" and extracted_dest is not None:
            strict_ocr = [value for value in nonvisible_originals(originals, expected_units) if not (allowed_originals and value in allowed_originals)]
            visible = "\n".join((expected_units or {}).values())
            for unit in extracted_dest.units:
                if not unit.meta.get("removedOnExport"):
                    continue
                compact = "".join(unit.text.split())
                for original in strict_ocr:
                    needle = "".join(original.split())
                    if needle and needle in compact and needle not in visible:
                        raise EngineError("导出 DOCX 内嵌图片 OCR 复检仍检测到原始敏感值")


def _apply_edits_to_paragraph(paragraph: etree._Element, edits: list[RedactionEdit]) -> None:
    segments = _paragraph_segments(paragraph)
    ordered_edits = sorted(edits, key=lambda e: (e.start, e.end))
    cursor = 0
    for edit in ordered_edits:
        if edit.start < cursor or edit.end <= edit.start:
            raise EngineError("段落内的脱敏区间重叠或不合法")
        cursor = edit.end
    for node, seg_start, seg_end in segments:
        original = node.text or ""
        local_edits: list[tuple[int, int, str]] = []
        for edit in ordered_edits:
            a = max(edit.start, seg_start)
            b = min(edit.end, seg_end)
            if b <= a:
                continue
            replacement = edit.alias if edit.start >= seg_start else ""
            local_edits.append((a - seg_start, b - seg_start, replacement))
        if not local_edits:
            continue
        new_text = original
        for a, b, replacement in sorted(local_edits, key=lambda item: item[0], reverse=True):
            new_text = new_text[:a] + replacement + new_text[b:]
        node.text = new_text
        if new_text != new_text.strip() or original != original.strip():
            node.set(f"{{{XML_NS}}}space", "preserve")


def _unwrap(node: etree._Element) -> None:
    parent = node.getparent()
    if parent is None:
        return
    index = parent.index(node)
    tail = node.tail
    for child in list(node):
        parent.insert(index, child)
        index += 1
    if tail:
        if index > 0:
            parent[index - 1].tail = (parent[index - 1].tail or "") + tail
    parent.remove(node)


def _safe_redacted_drawing(
    drawing: etree._Element,
    rel_targets: dict[str, str],
    redacted_media: set[str],
) -> bool:
    """Only a single DrawingML bitmap pointing at a rewritten media part may survive."""

    allowed_ns = {W_NS, A_NS, PIC_NS, WP_NS, R_NS}
    forbidden_local = {
        "chart", "relIds", "svgBlip", "oleObj", "videoFile", "audioFile", "wavAudioFile",
        "quickTimeFile", "contentPart", "txbxContent", "txbx", "control", "object", "pict",
        "AlternateContent", "extLst",
    }
    pics = [node for node in drawing.iter() if _local_and_ns(node.tag) == ("pic", PIC_NS)]
    blips = [node for node in drawing.iter() if _local_and_ns(node.tag) == ("blip", A_NS)]
    if len(pics) != 1 or len(blips) != 1:
        return False
    for node in drawing.iter():
        local, ns = _local_and_ns(node.tag)
        if ns not in allowed_ns or local in forbidden_local:
            return False
    blip = blips[0]
    if blip.get(f"{{{R_NS}}}link"):
        return False
    rid = blip.get(f"{{{R_NS}}}embed")
    if not rid or rel_targets.get(rid) not in redacted_media:
        return False
    return True


def _sanitize_story(root: etree._Element, approved_drawings: set[int] | None = None) -> None:
    # 先移除批注、修订删除内容、域指令、绘图/嵌入对象、AltChunk 等非白名单载体。
    keep_drawing_ids = approved_drawings or set()
    for node in list(root.iter()):
        if node is root:
            continue
        local, ns = _local_and_ns(node.tag)
        if local in _REMOVE_LOCAL and ns in (W_NS, MC_NS, "http://schemas.openxmlformats.org/officeDocument/2006/math"):
            if local == "drawing" and ns == W_NS and id(node) in keep_drawing_ids:
                continue
            parent = node.getparent()
            if parent is not None:
                parent.remove(node)
    # 再展开只作为容器、不需要保留属性的可见结构。
    for node in list(root.iter()):
        if node is root:
            continue
        local, ns = _local_and_ns(node.tag)
        if ns == W_NS and local in _UNWRAP_LOCAL:
            _unwrap(node)
    # 去掉可能含作者/外部标识的修订标识和 RSID 属性；w:rsid* 不属于内容语义。
    for node in root.iter():
        for attr in list(node.attrib):
            q = etree.QName(attr)
            if q.namespace == W_NS and q.localname.startswith("rsid"):
                del node.attrib[attr]
            elif q.localname in ("author", "date", "initials"):
                del node.attrib[attr]
            elif q.localname == "name" and q.namespace == WP_NS and _local_and_ns(node.tag)[0] == "docPr":
                del node.attrib[attr]


def _scan_xml_leaks(entries: dict[str, bytes], originals: list[str]) -> list[str]:
    needles = [value.encode("utf-8") for value in originals if value]
    leaks: list[str] = []
    for name, data in entries.items():
        if not (name.endswith(".xml") or name.endswith(".rels")):
            continue
        # 可见正文按 XML 文本节点检查，避免把纯格式标记误判为原文。
        root = safe_parse_xml(data, what=f"校验 {name}")
        for node in root.iter():
            pieces = []
            if node.text:
                pieces.append(node.text)
            if node.tail:
                pieces.append(node.tail)
            for attr_value in node.attrib.values():
                pieces.append(attr_value)
            text = "\x00".join(pieces)
            if not text:
                continue
            for needle in needles:
                if needle.decode("utf-8") in text:
                    leaks.append(name)
                    return leaks
    return leaks
