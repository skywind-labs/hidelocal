from __future__ import annotations

import os
import posixpath
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterable

from lxml import etree

from ..domain.errors import AppError, UnsupportedDocumentError


class EngineError(UnsupportedDocumentError):
    pass


def nonvisible_originals(
    originals: Iterable[str], expected_units: dict[str, str] | None
) -> list[str]:
    """Return accepted originals absent from the user-approved expected visible text.

    A value may legitimately remain in visible text when only some hit positions
    were rejected, or when another occurrence was never marked as a hit (for
    example, a manually added entity name). Those values still undergo exact
    expected-unit validation, but a whole-package zero-occurrence scan would
    reject the explicitly preserved visible text. Only values absent from the
    complete expected text are checked as strict whole-package leaks.
    """
    if not expected_units:
        return sorted({value for value in originals if value})
    visible = "\n".join(expected_units.values())
    return sorted({value for value in originals if value and value not in visible})


@dataclass(frozen=True)
class RedactionEdit:
    start: int
    end: int
    alias: str


def apply_text_edits(text: str, edits: Iterable[RedactionEdit]) -> str:
    """按非重叠区间替换原始文本；越界或重叠视为内部契约错误。"""

    ordered = sorted(edits, key=lambda e: (e.start, e.end))
    cursor = 0
    pieces: list[str] = []
    for edit in ordered:
        if edit.start < cursor or edit.start < 0 or edit.end > len(text) or edit.end <= edit.start:
            raise AppError("脱敏区间不合法", code="INVALID_EDIT", status_code=422)
        pieces.append(text[cursor : edit.start])
        pieces.append(edit.alias)
        cursor = edit.end
    pieces.append(text[cursor:])
    return "".join(pieces)


MAX_ZIP_ENTRIES = 5000
MAX_ZIP_ENTRY_BYTES = 64 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 160 * 1024 * 1024
MAX_ZIP_RATIO = 250


def _safe_member_name(name: str) -> str:
    if not name or "\x00" in name:
        raise EngineError("文档包含非法 ZIP 条目")
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or normalized.startswith("../") or "/../" in normalized or normalized == "..":
        raise EngineError("文档包含越界 ZIP 路径")
    if len(normalized) > 400:
        raise EngineError("文档包含超长 ZIP 路径")
    return normalized


def validate_zip(path: Path) -> list[str]:
    """检查 ZIP 容器：拒绝加密条目、重复名、路径穿越和压缩炸弹。"""

    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
    except (zipfile.BadZipFile, OSError) as exc:
        raise EngineError("文件不是有效的 Office 文档或已损坏") from exc
    if len(infos) > MAX_ZIP_ENTRIES:
        raise EngineError("文档内部条目过多，超过 P0 安全上限")
    names: set[str] = set()
    total = 0
    for info in infos:
        name = _safe_member_name(info.filename)
        if name.endswith("/"):
            continue
        if info.flag_bits & 0x1:
            raise EngineError("不支持加密的 Office 压缩包")
        if name in names:
            raise EngineError("文档包含重复内部条目")
        names.add(name)
        if info.file_size > MAX_ZIP_ENTRY_BYTES:
            raise EngineError("文档内部单个部件超过 P0 安全上限")
        total += info.file_size
        if total > MAX_ZIP_TOTAL_BYTES:
            raise EngineError("文档解压总量超过 P0 安全上限")
        if info.file_size > 1024 * 1024 and info.compress_size > 0:
            if info.file_size / info.compress_size > MAX_ZIP_RATIO:
                raise EngineError("文档压缩比异常，已中止处理")
    return sorted(names)


def read_zip_entries(path: Path) -> dict[str, bytes]:
    validated = set(validate_zip(path))
    result: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(path) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = _safe_member_name(info.filename)
                if name not in validated:
                    continue
                result[name] = zf.read(info)
    except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
        raise EngineError("无法读取 Office 文档内部部件") from exc
    return result


def safe_parse_xml(data: bytes, *, what: str = "XML 部件") -> etree._Element:
    if b"<!DOCTYPE" in data[:8192].upper() or b"<!ENTITY" in data[:8192].upper():
        raise EngineError(f"{what} 含不允许的 DTD/实体声明")
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        recover=False,
        huge_tree=False,
        remove_blank_text=False,
    )
    try:
        return etree.fromstring(data, parser=parser)
    except etree.XMLSyntaxError as exc:
        raise EngineError(f"{what} 格式损坏或不受支持") from exc


def serialize_xml(root: etree._Element) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def write_deterministic_zip(path: Path, entries: dict[str, bytes]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            info.create_system = 0
            zf.writestr(info, entries[name])
    os.replace(tmp, path)


def resolve_rel_target(rels_name: str, target: str) -> str:
    """将 OPC 关系目标解析成包内绝对部件名（无前导斜杠）。"""

    target = target.replace("\\", "/")
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    if rels_name == "_rels/.rels":
        base = ""
    else:
        # word/_rels/document.xml.rels -> word
        rels_dir = posixpath.dirname(rels_name)  # word/_rels
        base = posixpath.dirname(rels_dir)  # word
    return posixpath.normpath(posixpath.join(base, target))


def rels_source_part(rels_name: str) -> str:
    """返回 .rels 描述的主部件名；包级关系返回空串。"""

    if rels_name == "_rels/.rels":
        return ""
    rels_dir = posixpath.dirname(rels_name)
    parent = posixpath.dirname(rels_dir)
    stem = posixpath.basename(rels_name)[: -len(".rels")]
    return posixpath.join(parent, stem) if parent else stem


def rels_name_for(part: str) -> str:
    dirname, basename = posixpath.split(part)
    return posixpath.join(dirname, "_rels", basename + ".rels")


def filter_relationship_entries(
    entries: dict[str, bytes],
    *,
    rel_ns: str,
    kept_parts: set[str],
) -> dict[str, bytes]:
    """只保留指向白名单部件的关系，丢掉外链、宏、媒体、批注等。"""

    output: dict[str, bytes] = {}
    for name, data in entries.items():
        if not name.endswith(".rels"):
            continue
        root = safe_parse_xml(data, what=f"关系部件 {name}")
        for rel in list(root):
            if etree.QName(rel).localname != "Relationship":
                continue
            target_mode = (rel.get("TargetMode") or "").lower()
            target = rel.get("Target") or ""
            if target_mode == "external" or not target or target.startswith(("http:", "https:", "file:", "mailto:")):
                root.remove(rel)
                continue
            resolved = resolve_rel_target(name, target)
            if resolved not in kept_parts:
                root.remove(rel)
        output[name] = serialize_xml(root)
    return output


def trim_content_types(
    data: bytes,
    *,
    content_types_ns: str,
    kept_parts: set[str],
) -> bytes:
    root = safe_parse_xml(data, what="[Content_Types].xml")
    for override in list(root):
        if etree.QName(override).localname != "Override":
            continue
        part_name = (override.get("PartName") or "").lstrip("/")
        if part_name not in kept_parts:
            root.remove(override)
    return serialize_xml(root)


def copy_file_private(source: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(source, "rb") as src, open(dest, "wb") as out:
        while chunk := src.read(1024 * 1024):
            out.write(chunk)
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
