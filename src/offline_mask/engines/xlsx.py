from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

from ..domain.contracts import Extraction, Unit
from ..domain.task_control import checkpoint as cancellation_checkpoint
from .image import EMBEDDED_BITMAP_SUFFIXES, ocr_embedded_media
from .base import (
    EngineError,
    RedactionEdit,
    filter_relationship_entries,
    nonvisible_originals,
    read_zip_entries,
    resolve_rel_target,
    safe_parse_xml,
    serialize_xml,
    trim_content_types,
    validate_zip,
    write_deterministic_zip,
)


S_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
XML_NS = "http://www.w3.org/XML/1998/namespace"

_WORKSHEET_DROP = {
    "drawing",
    "drawingHF",
    "legacyDrawing",
    "legacyDrawingHF",
    "picture",
    "oleObjects",
    "controls",
    "webPublishItems",
    "tableParts",
    "extLst",
    "hyperlinks",
    "conditionalFormatting",
    "dataValidations",
    "dataConsolidate",
    "protectedRanges",
}
_CELL_DROP_ATTRS = {"cm", "vm", "ph"}


def _q(local: str, ns: str = S_NS) -> str:
    return f"{{{ns}}}{local}"


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname


def _descendant_text(container: etree._Element) -> str:
    pieces: list[str] = []
    for node in container.iter():
        if node is container or node.tag != _q("t"):
            continue
        hidden = False
        parent = node.getparent()
        while parent is not None and parent is not container:
            if parent.tag == _q("rPh"):
                hidden = True
                break
            parent = parent.getparent()
        if not hidden:
            pieces.append(node.text or "")
    return "".join(pieces)


@dataclass(frozen=True)
class _CellValue:
    kind: str  # shared | inline | str | d | number | bool | error | empty
    text: str
    shared_index: int | None = None


class XlsxEngine:
    name = "xlsx-ooxml"
    format = "xlsx"

    def extract(self, path: Path, *, display_name: str = "") -> Extraction:
        entries = read_zip_entries(path)
        if "xl/workbook.xml" not in entries or "xl/_rels/workbook.xml.rels" not in entries:
            raise EngineError("XLSX 缺少 workbook.xml 或工作簿关系部件")
        if any("vbaproject" in name.lower() for name in entries):
            raise EngineError("检测到含宏的 XLSX，P0 仅接受普通 XLSX")
        shared = _load_shared_strings(entries)
        sheets = _workbook_sheets(entries)
        if not sheets:
            raise EngineError("工作簿未包含任何可读取的工作表")
        units: list[Unit] = []
        unit_seq = 0
        warnings: list[str] = []
        scanned_refs: list[str] = []
        hidden_names: list[str] = []
        formulas = 0
        numeric_risk = 0
        for sheet in sheets:
            target = sheet.target
            if target not in entries:
                raise EngineError("工作表关系指向不存在或不受支持的部件")
            root = safe_parse_xml(entries[target], what=f"工作表 {sheet.name}")
            if _local(root) != "worksheet":
                raise EngineError("工作表部件类型不受支持")
            scanned_refs.append(target)
            if sheet.state in ("hidden", "veryHidden"):
                hidden_names.append(sheet.name)
            for cell, row_index in _iter_cells(root):
                ref = cell.get("r") or f"R{row_index + 1}C?"
                value = _read_cell(cell, shared)
                if value.text == "":
                    continue
                unit_seq += 1
                col_index = _column_index(ref)
                label = f"{sheet.name}!{ref}"
                if sheet.state in ("hidden", "veryHidden"):
                    label += "（隐藏表）"
                units.append(
                    Unit(
                        id=f"u{unit_seq:06d}",
                        kind="xlsx_cell",
                        label=label,
                        text=value.text,
                        meta={
                            "sheet_id": f"sheet:{len(scanned_refs) - 1}",
                            "sheet_name": sheet.name,
                            "row": row_index,
                            "col": col_index,
                            "ref": ref,
                        },
                    )
                )
                if _first_direct_child(cell, "f") is not None:
                    formulas += 1
                if value.kind == "number" and (
                    "e" in value.text.lower()
                    or (value.text.isdigit() and len(value.text) > 15)
                    or (value.text.startswith("+") or value.text.startswith("-"))
                    and len(value.text.strip("+-").split(".")[0]) > 15
                ):
                    numeric_risk += 1
        media_parts = sorted(name for name in entries if name.startswith("xl/media/"))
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
                    id=f"u{unit_seq:06d}", kind="xlsx_embedded_image_ocr",
                    label=f"内嵌图片 {posixpath.basename(part_name)} · 第 {frame} 帧 OCR（导出移除载体）",
                    text=text,
                    meta={"removedOnExport": True, "mediaPart": part_name, "frame": frame},
                ))
        if hidden_names:
            warnings.append("工作簿含隐藏工作表（" + "、".join(hidden_names) + "）：隐藏表文本同样参与识别并在导出时处理。")
        if any(name.startswith(("xl/comments", "xl/threadedComments")) for name in entries):
            warnings.append("工作簿含批注；批注不在命中列表中，导出时会整部件移除。")
        if media_parts:
            warnings.append(
                f"工作簿含 {len(media_parts)} 个图片/媒体部件；已对其中位图（最多 64 个）做本地 OCR，可参与识别与人工审阅，"
                "导出时会移除全部媒体；矢量图/EMF/SVG/音视频不做 OCR。"
            )
        if ocr_errors:
            warnings.append("部分内嵌位图无法解码，未纳入 OCR：" + "、".join(ocr_errors[:5]))
        if any(name.startswith(("xl/drawings/", "xl/charts/")) for name in entries):
            warnings.append("工作簿还含绘图或图表 XML；导出时会移除这些载体。")
        if any(name.startswith("xl/embeddings/") or "vba" in name.lower() for name in entries):
            warnings.append("工作簿含嵌入对象或宏载体，P0 不解析；导出时会移除。")
        if any(name.startswith("xl/externalLinks/") for name in entries) or _has_external_rels(entries):
            warnings.append("工作簿含外部链接或外部关系；导出时会移除。")
        if formulas:
            warnings.append(f"工作簿含 {formulas} 个带缓存的公式单元格；存在脱敏改动时，导出副本会把公式静态化为当前缓存值。")
        if numeric_risk:
            warnings.append("部分数值单元格以科学计数法或超过 15 位数字存储，可能已丢失精度；P0 不还原 Excel 的数字格式化显示。")
        if any(b"threadedComment" in data[:4000] for name, data in entries.items() if name.endswith(".xml")):
            warnings.append("工作簿含批注；批注不在命中列表中，导出时会整部件移除。")
        if not units:
            warnings.append("未从工作表文本或数值单元格中提取到内容。")
        return Extraction(
            format="xlsx",
            adapter=self.name,
            units=units,
            warnings=sorted(set(warnings), key=warnings.index),
            coverage={
                "textExtraction": True,
                "imageOcr": True,
                "imageOcrUnits": ocr_units,
                "sheets": scanned_refs,
                "hiddenSheets": hidden_names,
            },
        )

    def render(
        self,
        source_path: Path,
        dest_path: Path,
        *,
        edits_by_unit: dict[str, list[RedactionEdit]],
    ) -> None:
        cancellation_checkpoint()
        entries = read_zip_entries(source_path)
        if "xl/workbook.xml" not in entries or "xl/_rels/workbook.xml.rels" not in entries:
            raise EngineError("XLSX 缺少 workbook.xml 或工作簿关系部件")
        if any("vbaproject" in name.lower() for name in entries):
            raise EngineError("含宏的 XLSX 不进入导出")
        shared = _load_shared_strings(entries)
        sheets = _workbook_sheets(entries)
        has_any_edit = any(edits for edits in edits_by_unit.values())
        output: dict[str, bytes] = {}
        kept: set[str] = {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels"}
        for optional in ("xl/styles.xml", "xl/theme/theme1.xml"):
            if optional in entries:
                kept.add(optional)
        unit_seq = 0
        for sheet in sheets:
            cancellation_checkpoint()
            target = sheet.target
            if target not in entries:
                raise EngineError("工作表关系指向不存在或不受支持的部件")
            root = safe_parse_xml(entries[target], what=f"工作表 {sheet.name}")
            if _local(root) != "worksheet":
                raise EngineError("工作表部件类型不受支持")
            kept.add(target)
            for child in list(root):
                if _local(child) in _WORKSHEET_DROP:
                    root.remove(child)
            root.attrib.pop("codeName", None)
            for cell, _ in _iter_cells(root):
                cancellation_checkpoint()
                value = _read_cell(cell, shared)
                if value.text == "":
                    if value.kind == "shared":
                        # 空字符串也可能引用共享串；必须内联化后再删除 sharedStrings。
                        _rewrite_cell(cell, value, [], shared, has_any_edit)
                    continue
                unit_seq += 1
                unit_id = f"u{unit_seq:06d}"
                edits = edits_by_unit.get(unit_id, [])
                _rewrite_cell(cell, value, edits, shared, has_any_edit)
            output[target] = serialize_xml(root)

        workbook = safe_parse_xml(entries["xl/workbook.xml"], what="工作簿部件")
        for child in list(workbook):
            if _local(child) in ("externalReferences", "pivotCaches", "customWorkbookViews"):
                workbook.remove(child)
            elif has_any_edit and _local(child) == "definedNames":
                workbook.remove(child)
        file_sharing = next((c for c in workbook if _local(c) == "fileSharing"), None)
        if file_sharing is not None:
            workbook.remove(file_sharing)
        output["xl/workbook.xml"] = serialize_xml(workbook)

        for name in sorted(kept):
            cancellation_checkpoint()
            if name in output or name.endswith(".rels") or name == "[Content_Types].xml":
                continue
            output[name] = entries[name]
        rels_input = {
            name: entries[name]
            for name in ("_rels/.rels", "xl/_rels/workbook.xml.rels")
            if name in kept and name in entries
        }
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
    ) -> None:
        validate_zip(dest_path)
        dest_entries = read_zip_entries(dest_path)
        if "xl/workbook.xml" not in dest_entries or "xl/worksheets/sheet1.xml" not in dest_entries:
            # 不同生成器不一定从 sheet1.xml 起步，继续检查实际列出的工作表。
            if "xl/workbook.xml" not in dest_entries:
                raise EngineError("导出 XLSX 缺少工作簿部件")
        for name in dest_entries:
            low = name.lower()
            if "sharedstrings" in low or "vbaproject" in low or low.startswith(("xl/media/", "xl/drawings/", "xl/charts/", "xl/comments", "xl/threadedcomments", "xl/embeddings/")):
                raise EngineError("导出 XLSX 仍包含不允许的载体")
            if name.endswith(".rels"):
                root = safe_parse_xml(dest_entries[name], what="XLSX 关系")
                for rel in root:
                    if (rel.get("TargetMode") or "").lower() == "external":
                        raise EngineError("导出 XLSX 仍包含外部关系")
                for rel in root:
                    target = resolve_rel_target(name, rel.get("Target") or "")
                    if target not in dest_entries:
                        raise EngineError("导出 XLSX 含悬空关系")
        # Values explicitly preserved in the approved visible text are checked
        # by exact unit equality (and rejection counts) below. Strict XML scanning
        # covers values that the review plan removes completely.
        needles = nonvisible_originals(originals, expected_units)
        for name, data in dest_entries.items():
            if not (name.endswith(".xml") or name.endswith(".rels")):
                continue
            root = safe_parse_xml(data, what=f"校验 {name}")
            for node in root.iter():
                values = [node.text or "", node.tail or "", *node.attrib.values()]
                if any(needle in piece for piece in values for needle in needles):
                    raise EngineError("导出 XLSX 文本校验未通过：检测到原始敏感信息残留")
        actual_units: dict[str, str] | None = None
        if expected_units is not None or allowed_originals:
            actual_units = {unit.id: unit.text for unit in self.extract(dest_path).units}
            if expected_units is not None and actual_units != expected_units:
                raise EngineError("导出 XLSX 文本校验未通过：单元格内容与脱敏计划不一致")
        # 同一值只有部分位置被取消时，保留次数必须与审阅决定一致：
        # 少一次意味着改写了用户想保留的内容，多一次意味着已采用的命中仍泄漏原文。
        # 已完整移除的值仍由上方的原始 XML 零残留扫描负责。
        if allowed_originals and actual_units is not None:
            for value, allowed in allowed_originals.items():
                actual = sum(text.count(value) for text in actual_units.values())
                if actual != allowed:
                    raise EngineError("导出 XLSX 文本校验未通过：保留的原文数量与审阅决定不一致")


@dataclass(frozen=True)
class _Sheet:
    name: str
    target: str
    state: str


def _column_index(ref: str) -> int:
    """把 A1 引用中的列字母转换为 0 起始列号；异常引用返回 -1。"""
    letters = ""
    for ch in ref.upper():
        if "A" <= ch <= "Z":
            letters += ch
        else:
            break
    if not letters or len(letters) > 3:
        return -1
    value = 0
    for ch in letters:
        value = value * 26 + (ord(ch) - ord("A") + 1)
    return value - 1


def _load_shared_strings(entries: dict[str, bytes]) -> list[etree._Element]:
    data = entries.get("xl/sharedStrings.xml")
    if data is None:
        return []
    root = safe_parse_xml(data, what="共享字符串部件")
    if _local(root) != "sst":
        raise EngineError("共享字符串部件类型不受支持")
    return [child for child in root if child.tag == _q("si")]


def _workbook_sheets(entries: dict[str, bytes]) -> list[_Sheet]:
    workbook = safe_parse_xml(entries["xl/workbook.xml"], what="工作簿部件")
    rels = safe_parse_xml(entries["xl/_rels/workbook.xml.rels"], what="工作簿关系部件")
    rel_map: dict[str, str] = {}
    for rel in rels:
        if _local(rel) != "Relationship":
            continue
        if (rel.get("TargetMode") or "").lower() == "external":
            continue
        rel_id = rel.get("Id") or ""
        target = rel.get("Target") or ""
        if rel_id and target:
            rel_map[rel_id] = resolve_rel_target("xl/_rels/workbook.xml.rels", target)
    sheets: list[_Sheet] = []
    sheets_node = next((child for child in workbook if _local(child) == "sheets"), None)
    if sheets_node is None:
        raise EngineError("工作簿缺少 sheets 清单")
    for index, sheet in enumerate(sheets_node):
        if _local(sheet) != "sheet":
            continue
        name = sheet.get("name") or f"Sheet{index + 1}"
        state = sheet.get("state") or "visible"
        rid = sheet.get(_q("id", R_NS)) or sheet.get("id") or ""
        target = rel_map.get(rid)
        if not target:
            raise EngineError(f"工作表「{name}」缺少有效的关系目标")
        sheets.append(_Sheet(name=name, target=target, state=state))
    return sheets


def _iter_cells(root: etree._Element):
    """按文档顺序遍历 cell；只用命名空间内元素，避免把扩展节点当单元格。"""

    sheet_data = next((child for child in root if _local(child) == "sheetData"), None)
    if sheet_data is None:
        return
    for row_index, row in enumerate(child for child in sheet_data if child.tag == _q("row")):
        for cell in row:
            if cell.tag == _q("c"):
                yield cell, row_index


def _first_direct_child(cell: etree._Element, local: str) -> etree._Element | None:
    return next((child for child in cell if _local(child) == local), None)


def _read_cell(cell: etree._Element, shared: list[etree._Element]) -> _CellValue:
    kind = cell.get("t") or "n"
    if kind == "s":
        v = _first_direct_child(cell, "v")
        raw = (v.text or "").strip() if v is not None else ""
        if not raw.isdigit():
            raise EngineError("共享字符串索引不合法")
        index = int(raw)
        if index < 0 or index >= len(shared):
            raise EngineError("共享字符串索引超出范围")
        return _CellValue(kind="shared", text=_descendant_text(shared[index]), shared_index=index)
    if kind == "inlineStr":
        inline = _first_direct_child(cell, "is")
        return _CellValue(kind="inline", text=_descendant_text(inline) if inline is not None else "")
    v = _first_direct_child(cell, "v")
    if kind == "str":
        return _CellValue(kind="str", text=(v.text or "") if v is not None else "")
    if kind == "d":
        return _CellValue(kind="d", text=(v.text or "") if v is not None else "")
    if kind == "n":
        return _CellValue(kind="number", text=(v.text or "") if v is not None else "")
    if kind == "b":
        return _CellValue(kind="bool", text="")
    if kind == "e":
        return _CellValue(kind="error", text="")
    return _CellValue(kind="empty", text="")


def _set_inline_string(cell: etree._Element, text: str) -> None:
    for child in list(cell):
        if _local(child) in ("f", "v", "is", "extLst"):
            cell.remove(child)
    for attr in list(cell.attrib):
        if attr in _CELL_DROP_ATTRS:
            del cell.attrib[attr]
    cell.set("t", "inlineStr")
    is_el = etree.SubElement(cell, _q("is"))
    t_el = etree.SubElement(is_el, _q("t"))
    t_el.text = text
    t_el.set(_q("space", XML_NS), "preserve")


def _rewrite_cell(
    cell: etree._Element,
    value: _CellValue,
    edits: list[RedactionEdit],
    shared: list[etree._Element],
    has_any_edit: bool,
) -> None:
    text = value.text
    if edits:
        ordered = sorted(edits, key=lambda e: (e.start, e.end))
        cursor = 0
        for edit in ordered:
            if edit.start < cursor or edit.end <= edit.start or edit.end > len(text):
                raise EngineError("单元格内的脱敏区间重叠或不合法")
            cursor = edit.end
        cursor = 0
        pieces: list[str] = []
        for edit in ordered:
            pieces.append(text[cursor : edit.start])
            pieces.append(edit.alias)
            cursor = edit.end
        pieces.append(text[cursor:])
        # 命中后不再保留公式/数值类型，避免重新计算或数字格式化暴露原文。
        _set_inline_string(cell, "".join(pieces))
        return
    if value.kind == "shared":
        # 共享字符串必须全部内联化，才能彻底删除 sharedStrings.xml。
        index = value.shared_index
        for child in list(cell):
            if _local(child) in ("f", "v", "is", "extLst"):
                cell.remove(child)
        for attr in list(cell.attrib):
            if attr in _CELL_DROP_ATTRS:
                del cell.attrib[attr]
        cell.set("t", "inlineStr")
        is_el = etree.SubElement(cell, _q("is"))
        if index is not None and 0 <= index < len(shared):
            for child in shared[index]:
                if _local(child) == "rPh":
                    continue
                is_el.append(etree.fromstring(etree.tostring(child)))
        return
    if has_any_edit and value.kind == "str" and _first_direct_child(cell, "f") is not None:
        # 任何命中都能改变公式输入；带字符串缓存的公式转为内联静态值。
        _set_inline_string(cell, text)
        return
    if has_any_edit and value.kind == "number":
        formula = _first_direct_child(cell, "f")
        if formula is not None:
            cell.remove(formula)
    # 其余（包括 inlineStr、d、普通数值）保持其类型与缓存值。


def _has_external_rels(entries: dict[str, bytes]) -> bool:
    for name, data in entries.items():
        if name.endswith(".rels") and (b'TargetMode="External"' in data or b'TargetMode="external"' in data):
            return True
    return False
