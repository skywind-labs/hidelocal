"""文件级代号还原：只恢复某次 alias-map 导出中实际采用 alias 模式的代号。

仅支持可由结构化/原始文本重写的格式（TXT/MD/CSV/DOCX/XLSX/原生 PPTX）；
PDF、扫描件和图像不做“像素反脱敏”。
还原在独立临时目录中完成，不覆盖用户上传的脱敏文件，也不回写项目源件。
"""
from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from ..domain.contracts import Project
from ..domain.errors import AppError, ConflictError, NotFoundError
from ..engines import RedactionEdit
from ..engines.base import apply_text_edits
from .store import ENGINES


RESTORABLE_FORMATS = ("txt", "md", "csv", "docx", "xlsx", "pptx")


def restore_file(project: Project, *, export_id: str | None, record_id: str, redacted_path: Path, fmt: str) -> dict:
    target_id = export_id or project.last_export_id
    if not target_id:
        raise ConflictError("请先完成一次导出并生成代号映射", code="NO_EXPORT", status_code=409)
    export = project.exports.get(target_id)
    if export is None:
        raise ConflictError("指定的导出记录不存在", code="NO_EXPORT", status_code=409)
    exported = next((f for f in export.files if f.record_id == record_id), None)
    if exported is None:
        raise NotFoundError("该导出记录不包含此文件")
    fmt = (fmt or "").lower()
    if fmt not in RESTORABLE_FORMATS:
        raise AppError("文件级还原仅支持 TXT、MD、CSV、DOCX、XLSX、PPTX；PDF 与图像不提供反脱敏", code="RESTORE_FORMAT_UNSUPPORTED", status_code=415)
    alias_to_original: dict[str, str] = {}
    for item in export.mapping.get("entities", []):
        key = project.entity_by_id.get(item.get("entityId") or "")
        entity = project.entities.get(key or "")
        alias = item.get("mainAlias")
        if entity is None or not isinstance(alias, str) or not alias:
            raise AppError("代号映射与项目 Vault 不一致", code="MAPPING_INVALID", status_code=500)
        alias_to_original[alias] = entity.original
    engine = ENGINES[fmt]
    extraction = engine.extract(redacted_path, display_name=exported.name)
    aliases = sorted(alias_to_original, key=lambda a: (-len(a), a))
    pattern = re.compile("|".join(re.escape(a) for a in aliases)) if aliases else None
    edits_by_unit: dict[str, list[RedactionEdit]] = {}
    expected_units: dict[str, str] = {}
    counts: dict[str, int] = {}
    for unit in extraction.units:
        edits: list[RedactionEdit] = []
        if pattern is not None:
            for m in pattern.finditer(unit.text):
                alias = m.group(0)
                edits.append(RedactionEdit(start=m.start(), end=m.end(), alias=alias_to_original[alias]))
                counts[alias] = counts.get(alias, 0) + 1
        if edits:
            edits_by_unit[unit.id] = edits
        expected_units[unit.id] = apply_text_edits(unit.text, edits)
    tmp_root = Path(tempfile.mkdtemp(prefix=".restore-", dir=str(project.runtime_dir)))
    try:
        dest = tmp_root / f"restored.{fmt}"
        engine.render(redacted_path, dest, edits_by_unit=edits_by_unit)
        # 还原结果应精确等于按映射独立计算的预期；输出不可含未知改写的额外结构。
        engine.verify(redacted_path, dest, originals=[], expected_units=expected_units)
        bytes_out = dest.read_bytes()
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    return {
        "data": bytes_out,
        "replaced": sum(counts.values()),
        "usedAliases": len(counts),
        "format": fmt,
        "exportId": target_id,
        "recordId": record_id,
        "filename": f"{Path(exported.name).stem}.restored.{fmt}",
    }
