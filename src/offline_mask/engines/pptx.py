from __future__ import annotations

import posixpath
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

from ..domain.contracts import Extraction, Unit
from ..domain.task_control import checkpoint as cancellation_checkpoint
from .image import EMBEDDED_BITMAP_SUFFIXES, ocr_embedded_media, redact_embedded_bitmap
from .base import (
    EngineError,
    RedactionEdit,
    filter_relationship_entries,
    nonvisible_originals,
    read_zip_entries,
    rels_name_for,
    rels_source_part,
    resolve_rel_target,
    safe_parse_xml,
    serialize_xml,
    trim_content_types,
    validate_zip,
    write_deterministic_zip,
)


_NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
_R_NS = _NS["r"]
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_XML_NS = "http://www.w3.org/XML/1998/namespace"
_PART_FAMILIES = (
    "ppt/presentation.xml", "ppt/presProps.xml", "ppt/viewProps.xml", "ppt/tableStyles.xml",
)
_PART_PREFIXES = ("ppt/slides/", "ppt/slideLayouts/", "ppt/slideMasters/", "ppt/theme/")
_NEVER_KEEP = ("vbaproject", "embeddings/", "media/", "drawings/", "charts/", "diagrams/",
               "comments", "notesSlides/", "notesMasters/", "externalLinks/", "customXml/")


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname


def _is_media_or_metadata(name: str) -> bool:
    low = name.lower()
    return any(token in low for token in _NEVER_KEEP)


def _rels(entries: dict[str, bytes], name: str) -> dict[str, str]:
    if name not in entries:
        return {}
    root = safe_parse_xml(entries[name], what=f"演示文稿关系 {name}")
    return {
        rel.get("Id", ""): rel.get("Target", "")
        for rel in root
        if _local(rel) == "Relationship" and (rel.get("TargetMode") or "").lower() != "external"
    }


@dataclass(frozen=True)
class _Slide:
    target: str
    page: int


def _slides(entries: dict[str, bytes]) -> list[_Slide]:
    if "ppt/presentation.xml" not in entries or "ppt/_rels/presentation.xml.rels" not in entries:
        raise EngineError("PPTX 缺少 presentation.xml 或演示文稿关系部件")
    root = safe_parse_xml(entries["ppt/presentation.xml"], what="演示文稿部件")
    rels = _rels(entries, "ppt/_rels/presentation.xml.rels")
    result: list[_Slide] = []
    for slide_id in root.xpath("./p:sldIdLst/p:sldId", namespaces=_NS):
        target = rels.get(slide_id.get(f"{{{_R_NS}}}id", ""))
        if not target:
            raise EngineError("演示文稿的幻灯片列表引用了缺失的关系")
        part = resolve_rel_target("ppt/_rels/presentation.xml.rels", target)
        if part not in entries:
            raise EngineError("演示文稿的幻灯片列表指向不存在的页面")
        result.append(_Slide(part, len(result) + 1))
    if not result:
        raise EngineError("演示文稿未包含任何幻灯片页面")
    return result


def _paragraph_nodes(root: etree._Element) -> list[etree._Element]:
    return list(root.xpath(".//a:p", namespaces=_NS))


def _paragraph_text(paragraph: etree._Element) -> str:
    pieces: list[str] = []
    for child in paragraph:
        name = _local(child)
        if name == "r":
            for node in child:
                if _local(node) == "t":
                    pieces.append(node.text or "")
        elif name == "br":
            pieces.append("\n")
    return "".join(pieces)


def _run_text(run: etree._Element) -> str:
    return "".join(node.text or "" for node in run if _local(node) == "t")


def _set_run_text(run: etree._Element, text: str) -> None:
    """Replace only a run's text payload; its rPr, language, and other properties stay intact."""

    texts = [node for node in run if _local(node) == "t"]
    holder = texts[0] if texts else etree.SubElement(run, f"{{{_NS['a']}}}t")
    for extra in texts[1:]:
        run.remove(extra)
    holder.text = text
    holder.set(f"{{{_XML_NS}}}space", "preserve")


def _apply_run_text_edits(original: str, seg_start: int, edits: list[RedactionEdit]) -> tuple[str, bool]:
    """Clip paragraph-level edits to one run and return (new_text, changed).

    An edit crossing several runs is written only into the first run whose text
    contains its start; following runs only lose the covered characters. This
    keeps untouched `a:rPr` formatting on every run while still inserting each
    alias exactly once.
    """

    seg_end = seg_start + len(original)
    local_edits: list[tuple[int, int, str]] = []
    for edit in edits:
        left = max(edit.start, seg_start)
        right = min(edit.end, seg_end)
        if right <= left:
            continue
        replacement = edit.alias if seg_start <= edit.start < seg_end else ""
        local_edits.append((left - seg_start, right - seg_start, replacement))
    if not local_edits:
        return original, False
    updated = original
    for left, right, replacement in sorted(local_edits, key=lambda item: item[0], reverse=True):
        updated = updated[:left] + replacement + updated[right:]
    return updated, True


def _alias_run(template: etree._Element | None, alias: str) -> etree._Element:
    run = etree.Element(f"{{{_NS['a']}}}r")
    if template is not None:
        props = next((child for child in template if _local(child) == "rPr"), None)
        if props is not None:
            run.append(etree.fromstring(etree.tostring(props)))
    _set_run_text(run, alias)
    return run


def _apply_paragraph_edits(paragraph: etree._Element, edits: list[RedactionEdit]) -> None:
    """Redact a paragraph in place while preserving mixed run formatting.

    Unlike the old paragraph-flattening implementation, untouched runs keep
    their complete XML children (including ``a:rPr`` solid fill, font, language,
    underline, hyperlink properties and kerning). A replacement that begins in
    a run inherits that run's formatting; a replacement beginning on an
    explicit line break receives a new run cloned from the nearest text run.
    """

    ordered = sorted(edits, key=lambda edit: (edit.start, edit.end))
    cursor = 0
    for edit in ordered:
        if edit.start < cursor or edit.start < 0 or edit.end <= edit.start or edit.end > len(_paragraph_text(paragraph)):
            raise EngineError("演示文稿段落内的脱敏区间重叠或不合法")
        cursor = edit.end
    children = list(paragraph)
    spans: list[tuple[etree._Element, int, int]] = []
    offset = 0
    nearest_run: etree._Element | None = None
    previous_runs: dict[int, etree._Element | None] = {}
    for child in children:
        name = _local(child)
        previous_runs[id(child)] = nearest_run
        if name == "r":
            text = _run_text(child)
            spans.append((child, offset, offset + len(text)))
            offset += len(text)
            if text:
                nearest_run = child
        elif name == "br":
            spans.append((child, offset, offset + 1))
            offset += 1
    next_run: etree._Element | None = None
    next_runs: dict[int, etree._Element | None] = {}
    for child in reversed(children):
        next_runs[id(child)] = next_run
        if _local(child) == "r" and _run_text(child):
            next_run = child
    emitted_aliases: set[int] = set()
    for child, seg_start, seg_end in spans:
        if _local(child) == "r":
            original = _run_text(child)
            updated, changed = _apply_run_text_edits(original, seg_start, ordered)
            if changed:
                _set_run_text(child, updated)
                # Keep the run's a:rPr even if its original characters were all removed.
                if updated == "" and original != "":
                    parent = child.getparent()
                    if parent is not None:
                        parent.remove(child)
                # Mark aliases that begin in this run as emitted.
                for index, edit in enumerate(ordered):
                    if seg_start <= edit.start < seg_end:
                        emitted_aliases.add(index)
        elif _local(child) == "br":
            # An edit fully covering an explicit line break removes that break;
            # an alias beginning on the break is inserted before it.
            for index, edit in enumerate(ordered):
                if edit.start <= seg_start < edit.end:
                    parent = child.getparent()
                    if parent is None:
                        continue
                    if edit.start == seg_start and index not in emitted_aliases:
                        template = previous_runs.get(id(child)) or next_runs.get(id(child))
                        new_run = _alias_run(template, edit.alias)
                        parent.insert(parent.index(child), new_run)
                        emitted_aliases.add(index)
                    parent.remove(child)
                    break
    # Any edit that starts at the very end of extractable text (only possible
    # for an empty paragraph span) still needs one explicit run for its alias.
    for index, edit in enumerate(ordered):
        if index in emitted_aliases:
            continue
        parent = paragraph
        template = next((c for c, _, _ in spans if _local(c) == "r"), None)
        new_run = _alias_run(template, edit.alias)
        end = next((child for child in parent if _local(child) == "endParaRPr"), None)
        if end is None:
            parent.append(new_run)
        else:
            parent.insert(parent.index(end), new_run)


def _approved_picture_rids(entries: dict[str, bytes], slides: list[_Slide], ocr_media: set[str]) -> dict[str, set[str]]:
    """Only OCR-decoded bitmap relationships on actual slides are candidates for controlled in-place redaction."""
    result: dict[str, set[str]] = {}
    for slide in slides:
        rel_name = rels_name_for(slide.target)
        if rel_name not in entries:
            continue
        for rel in safe_parse_xml(entries[rel_name], what=f"幻灯片关系 {rel_name}"):
            if _local(rel) != "Relationship" or (rel.get("TargetMode") or "").lower() == "external":
                continue
            if not (rel.get("Type") or "").endswith("/image"):
                continue
            target = resolve_rel_target(rel_name, rel.get("Target") or "")
            if target in ocr_media and target in entries:
                result.setdefault(slide.target, set()).add(rel.get("Id") or "")
    return result


_UNSAFE_PIC = {"extLst", "oleObj", "hlinkClick", "hlinkHover", "AlternateContent", "videoFile", "audioFile", "wavAudioFile", "quickTimeFile"}


def _sanitize_approved_pic(pic: etree._Element, approved_rids: set[str]) -> bool:
    blips = [node for node in pic.iter() if _local(node) == "blip"]
    if len(blips) != 1:
        return False
    blip = blips[0]
    rid = blip.get(f"{{{_R_NS}}}embed")
    if not rid or rid not in approved_rids or blip.get(f"{{{_R_NS}}}link"):
        return False
    for node in pic.iter():
        if node is not pic and _local(node) in _UNSAFE_PIC:
            return False
        for key in list(node.attrib):
            if key == f"{{{_R_NS}}}embed" and node is blip:
                continue
            if key.startswith(f"{{{_R_NS}}}") or key.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/math}"):
                del node.attrib[key]
            elif etree.QName(key).localname in {"descr", "title"}:
                del node.attrib[key]
    return True


def _prune_shape_tree(root: etree._Element, approved_rids: set[str] | None = None, preserved_blips: set[etree._Element] | None = None) -> None:
    """Remove active/non-text carriers and every relationship reference outside the visible text."""

    preserved = preserved_blips if preserved_blips is not None else set()
    for child in list(root):
        name = _local(child)
        if name in {"timing", "transition", "extLst", "controls", "oleObj", "AlternateContent"}:
            root.remove(child)
            continue
        if name == "pic":
            if not _sanitize_approved_pic(child, approved_rids or set()):
                root.remove(child)
            else:
                preserved.add(next(node for node in child.iter() if _local(node) == "blip"))
            continue
        if name == "graphicFrame" and not child.xpath(".//a:tbl", namespaces=_NS):
            root.remove(child)
            continue
        _prune_shape_tree(child, approved_rids, preserved)
    for node in list(root.iter()):
        if node is root:
            continue
        if _local(node) in {"hlinkClick", "hlinkHover", "blip", "fld", "animation"}:
            if _local(node) == "blip" and node in preserved:
                continue
            parent = node.getparent()
            if parent is not None:
                parent.remove(node)
    for node in root.iter():
        for key in list(node.attrib):
            if _local(node) == "blip" and node in preserved and key == f"{{{_R_NS}}}embed":
                continue
            if key.startswith(f"{{{_R_NS}}}") and _local(node) in {"sldLayoutId", "sldMasterId", "sldId"}:
                continue
            if key.startswith(f"{{{_R_NS}}}") or key.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/math}"):
                del node.attrib[key]
            elif etree.QName(key).localname in {"descr", "title"}:
                del node.attrib[key]


def _kept_parts(entries: dict[str, bytes], slides: list[_Slide], approved_media: set[str] | None = None) -> set[str]:
    kept = set(_PART_FAMILIES)
    kept.update(slide.target for slide in slides)
    kept.update(name for name in entries if name.startswith(_PART_PREFIXES) and name.endswith(".xml"))
    kept.update(approved_media or set())
    return {name for name in kept if name in entries and (not _is_media_or_metadata(name) or name in (approved_media or set()))}


class PptxEngine:
    """Native editable PPTX: redact paragraph XML, remove notes/comments/media/external carriers."""

    name = "pptx-ooxml"
    format = "pptx"

    def extract(self, path: Path, *, display_name: str = "") -> Extraction:
        entries = read_zip_entries(path)
        if any("vbaproject" in name.lower() for name in entries):
            raise EngineError("检测到含宏的 PPTX，原生导出仅接受普通演示文稿")
        slides = _slides(entries)
        units: list[Unit] = []
        warnings: list[str] = []
        scanned: list[str] = []
        seq = 0
        for slide in slides:
            cancellation_checkpoint()
            root = safe_parse_xml(entries[slide.target], what=f"幻灯片第 {slide.page} 页")
            if _local(root) != "sld":
                raise EngineError("幻灯片部件类型不受支持")
            scanned.append(slide.target)
            for number, paragraph in enumerate(_paragraph_nodes(root), start=1):
                text = _paragraph_text(paragraph)
                if not text:
                    continue
                seq += 1
                units.append(Unit(
                    id=f"u{seq:06d}", kind="slideParagraph",
                    label=f"幻灯片 {slide.page} · 段落 {number}", text=text,
                    meta={"page": slide.page, "paragraph": number},
                ))
        low = [name.lower() for name in entries]
        media_parts = sorted(name for name in entries if name.startswith("ppt/media/"))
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
                seq += 1
                ocr_units += 1
                units.append(Unit(
                    id=f"u{seq:06d}", kind="pptx_embedded_image_ocr",
                    label=f"内嵌图片 {posixpath.basename(part_name)} · 第 {frame} 帧 OCR",
                    text=text,
                    meta={"removedOnExport": True, "mediaPart": part_name, "frame": frame},
                ))
        if any("notesSlides/" in name or "notesslides/" in name for name in low):
            warnings.append("演示文稿含演讲者备注；备注不在命中列表中，导出时会整部件移除。")
        if any("comment" in name for name in low):
            warnings.append("演示文稿含批注；批注不在命中列表中，导出时会整部件移除。")
        if media_parts:
            warnings.append(
                f"演示文稿含 {len(media_parts)} 个图片/媒体部件；已对其中位图（最多 64 个）做本地 OCR，可参与识别与人工审阅，"
                "导出时会移除全部媒体；矢量图/EMF/SVG/音视频不做 OCR，可编辑文本、形状与表格继续保留。"
            )
        if ocr_errors:
            warnings.append("部分内嵌位图无法解码，未纳入 OCR：" + "、".join(ocr_errors[:5]))
        if any("ppt/charts/" in name or "ppt/diagrams/" in name or "ppt/embeddings/" in name for name in low):
            warnings.append("演示文稿含图表、SmartArt 或嵌入对象；这些载体不在文字命中列表中，导出时会移除。")
        if any(".rels" in name and b'TargetMode="External"' in entries[name] or b"TargetMode='External'" in entries[name] for name in entries if name.endswith(".rels")):
            warnings.append("演示文稿含外部关系（例如外部链接）；导出时会移除。")
        if not units:
            warnings.append("未从幻灯片文本框中提取到内容。")
        return Extraction(
            format="pptx", adapter=self.name, units=units,
            warnings=sorted(set(warnings), key=warnings.index),
            coverage={
                "textExtraction": True, "imageOcr": True, "imageOcrUnits": ocr_units,
                "slides": scanned, "nativeFormat": True,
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
        if any("vbaproject" in name.lower() for name in entries):
            raise EngineError("含宏的 PPTX 不进入导出")
        slides = _slides(entries)
        in_place = media_policy == "redact"
        ocr_media: set[str] = set()
        approved: dict[str, set[str]] = {}
        media_edits: dict[str, dict[int, list[RedactionEdit]]] = {}
        if in_place:
            meta_by_id = unit_meta if unit_meta is not None else {u.id: u.meta for u in self.extract(source_path).units}
            for uid, edits in edits_by_unit.items():
                meta = meta_by_id.get(uid) or {}
                part = meta.get("mediaPart")
                if edits and isinstance(part, str) and part.startswith("ppt/media/") and part in entries:
                    ocr_media.add(part)
                    media_edits.setdefault(part, {}).setdefault(int(meta.get("frame", 1)), []).extend(edits)
            approved = _approved_picture_rids(entries, slides, ocr_media)
        approved_media = {resolve_rel_target(rels_name_for(s.target), rel.get("Target") or "")
                          for s in slides if s.target in approved and rels_name_for(s.target) in entries
                          for rel in safe_parse_xml(entries[rels_name_for(s.target)], what="幻灯片关系")
                          if rel.get("Id") in approved[s.target]}
        kept = _kept_parts(entries, slides, approved_media)
        output: dict[str, bytes] = {}
        seq = 0
        for slide in slides:
            cancellation_checkpoint()
            root = safe_parse_xml(entries[slide.target], what=f"幻灯片第 {slide.page} 页")
            for number, paragraph in enumerate(_paragraph_nodes(root), start=1):
                if not _paragraph_text(paragraph):
                    continue
                seq += 1
                edits = edits_by_unit.get(f"u{seq:06d}", [])
                if edits:
                    _apply_paragraph_edits(paragraph, edits)
            _prune_shape_tree(root, approved.get(slide.target, set()) if in_place else None)
            output[slide.target] = serialize_xml(root)
        for part in sorted(approved_media):
            cancellation_checkpoint()
            if part in media_edits:
                output[part] = redact_embedded_bitmap(entries[part], part, media_edits[part])
            else:
                output[part] = entries[part]
        for name in sorted(kept):
            cancellation_checkpoint()
            if name in output or name == "ppt/presentation.xml":
                continue
            root = safe_parse_xml(entries[name], what=f"演示文稿部件 {name}")
            if name.endswith((".xml", ".rels")) and not name.endswith(".rels") and name.startswith(("ppt/slideLayouts/", "ppt/slideMasters/", "ppt/theme/")):
                # Layout/master may carry logos, icons or hyperlinks; only the slide text pipeline is preserved.
                if name.startswith(("ppt/slideLayouts/", "ppt/slideMasters/")):
                    _prune_shape_tree(root)
                output[name] = serialize_xml(root)
            else:
                output[name] = entries[name]
        presentation = safe_parse_xml(entries["ppt/presentation.xml"], what="演示文稿部件")
        for child in list(presentation):
            if _local(child) in {"embeddedFontLst", "notesMasterIdLst", "handoutMasterIdLst", "extLst", "custShowLst"}:
                presentation.remove(child)
        # Keep r:id on sldMasterId/sldId/handout references: each retained relationship was
        # already filtered against the whitelist above; removed masters no longer have nodes.
        output["ppt/presentation.xml"] = serialize_xml(presentation)
        rel_names = {"_rels/.rels", rels_name_for("ppt/presentation.xml")}
        rel_names.update(rels_name_for(name) for name in kept if not name.endswith(".rels"))
        rel_input = {name: entries[name] for name in rel_names if name in entries}
        output.update(filter_relationship_entries(rel_input, rel_ns=_REL_NS, kept_parts=kept))
        output["[Content_Types].xml"] = trim_content_types(
            entries["[Content_Types].xml"], content_types_ns=_CT_NS, kept_parts=set(output) | kept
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
        unit_meta: dict[str, dict] | None = None,
    ) -> None:
        validate_zip(dest_path)
        entries = read_zip_entries(dest_path)
        _slides(entries)
        allowed_media: set[str] = set()
        if media_policy == "redact":
            src_entries = read_zip_entries(source_path)
            src_slides = _slides(src_entries)
            src_ocr = {u.meta.get("mediaPart") for u in self.extract(source_path).units if u.kind == "pptx_embedded_image_ocr"}
            src_approved = _approved_picture_rids(src_entries, src_slides, {m for m in src_ocr if isinstance(m, str)})
            for slide in src_slides:
                rel_name = rels_name_for(slide.target)
                if slide.target in src_approved and rel_name in src_entries:
                    for rel in safe_parse_xml(src_entries[rel_name], what="源幻灯片关系"):
                        if rel.get("Id") in src_approved[slide.target]:
                            allowed_media.add(resolve_rel_target(rel_name, rel.get("Target") or ""))
        for name, data in entries.items():
            low = name.lower()
            if (_is_media_or_metadata(low) and name not in allowed_media) or "vbaproject" in low:
                raise EngineError("导出 PPTX 仍包含不允许的载体")
            if name in allowed_media and not low.startswith("ppt/media/"):
                raise EngineError("导出 PPTX 的内嵌媒体路径不在允许范围")
            if name.endswith(".rels"):
                root = safe_parse_xml(data, what="PPTX 关系")
                for rel in root:
                    if (rel.get("TargetMode") or "").lower() == "external":
                        raise EngineError("导出 PPTX 仍包含外部关系")
                for rel in root:
                    target = resolve_rel_target(name, rel.get("Target") or "")
                    if target not in entries:
                        raise EngineError("导出 PPTX 含悬空关系")
            if name.endswith(".xml"):
                root = safe_parse_xml(data, what=f"校验 {name}")
                for node in root.iter():
                    if any(key.startswith(f"{{{_R_NS}}}") for key in node.attrib) and _local(node) not in {"sldId", "sldMasterId", "sldLayoutId", "blip"}:
                        raise EngineError("导出 PPTX 含未清理的关系引用")
        needles = nonvisible_originals(originals, expected_units)
        for name, data in entries.items():
            if not (name.endswith(".xml") or name.endswith(".rels")):
                continue
            root = safe_parse_xml(data, what=f"校验 {name}")
            for node in root.iter():
                values = [node.text or "", node.tail or "", *node.attrib.values()]
                if any(needle in piece for piece in values for needle in needles):
                    raise EngineError("导出 PPTX 文本校验未通过：检测到原始敏感信息残留")
        extracted_dest = self.extract(dest_path)
        actual = {unit.id: unit.text for unit in extracted_dest.units if not unit.meta.get("removedOnExport")}
        if expected_units is not None and actual != expected_units:
            raise EngineError("导出 PPTX 文本校验未通过：幻灯片段落内容与脱敏计划不一致")
        strict_ocr = [value for value in needles if not (allowed_originals and value in allowed_originals)]
        if strict_ocr:
            ocr_actual = "\n".join(unit.text for unit in extracted_dest.units if unit.meta.get("removedOnExport"))
            if any(value in ocr_actual for value in strict_ocr):
                raise EngineError("导出 PPTX OCR 复检未通过：内嵌位图仍可识别出原始敏感信息")
        if allowed_originals:
            for value, allowed in allowed_originals.items():
                found = sum(unit.text.count(value) for unit in extracted_dest.units)
                if found != allowed:
                    raise EngineError("导出 PPTX 文本校验未通过：保留的原文数量与审阅决定不一致")
