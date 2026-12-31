from __future__ import annotations

import copy
import hashlib
import atexit
import os
import re
import secrets
import shutil
import threading
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..detectors.keywords import clean_keywords
from ..domain.aliases import default_alias, entity_key, validate_alias, validate_mode
from ..domain.aliases import REDACTION_MODES
from ..domain.categories import (
    category_catalog,
    category_for,
    normalize_category_selection,
    review_level,
    status_for,
)
from ..domain.contracts import (
    CURRENT_DETECTION_REVISION,
    Candidate,
    Entity,
    ExportRecord,
    Hit,
    Project,
    Record,
    SUPPORTED_FORMATS,
)
from ..domain.errors import AppError, ConflictError, NotFoundError
from ..domain.policy import detect_text
from ..domain.rule_dsl import build_rule_scope_map, normalize_rules
from ..domain.ruleset import (
    IMPORT_MODES,
    build_import_preview,
    build_ruleset,
    rules_config_checksum,
)
from ..engines import DocxEngine, ImageEngine, PdfEngine, PptxEngine, TextEngine, XlsxEngine
from ..engines.legacy import LEGACY_FORMATS, convert_legacy_office
from .audit import append_audit, read_audit
from .persistence import VaultPersistence


ENGINES = {
    "pdf": PdfEngine(), "docx": DocxEngine(), "xlsx": XlsxEngine(), "pptx": PptxEngine(),
    "txt": TextEngine("txt"), "md": TextEngine("md"), "csv": TextEngine("csv"),
    "png": ImageEngine("png"), "jpg": ImageEngine("jpg"), "jpeg": ImageEngine("jpeg"),
    "bmp": ImageEngine("bmp"), "tif": ImageEngine("tif"), "tiff": ImageEngine("tiff"),
    "webp": ImageEngine("webp"), "gif": ImageEngine("gif"),
}
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_RULE_HISTORY = 50
_ID_UNSAFE = re.compile(r"[\x00-\x1f\x7f]")


def utc_stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_project_name(name: str | None) -> str:
    cleaned = unicodedata.normalize("NFC", (name or "").strip())[:60]
    return cleaned or f"未命名项目 {datetime.now().strftime('%m-%d %H:%M')}"


def clean_relative_path(raw: str | None, fallback_name: str) -> str:
    """规范化浏览器提供的相对路径；不接受绝对路径、盘符或 ..。"""

    value = (raw or fallback_name or "file").replace("\\", "/")
    if _ID_UNSAFE.search(value):
        raise AppError("文件路径包含控制字符", code="INVALID_PATH", status_code=400)
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value):
        raise AppError("文件路径需为相对路径", code="INVALID_PATH", status_code=400)
    parts: list[str] = []
    for part in value.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise AppError("文件路径包含越界片段", code="INVALID_PATH", status_code=400)
        if len(part) > 200:
            raise AppError("文件路径片段过长", code="INVALID_PATH", status_code=400)
        parts.append(part)
    if not parts:
        raise AppError("文件路径为空", code="INVALID_PATH", status_code=400)
    result = "/".join(parts)
    if len(result) > 500:
        raise AppError("文件相对路径过长", code="INVALID_PATH", status_code=400)
    return result


def _overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def _review_evidence(candidate: Candidate, level: str, display_label: str) -> str:
    """Human-readable reason only; never expose regexes, detector names or model names."""
    if candidate.evidence:
        return candidate.evidence
    if candidate.source == "builtin":
        return "格式或校验规则确认；适用于高确定性标识"
    if candidate.source in {"custom_rule", "custom_keyword"}:
        return "命中您在项目中配置的规则或关键词"
    if level == "medium":
        return "依据上下文线索判断，需要您确认"
    return f"作为可能的{display_label}提示，未自动参与脱敏"


class VaultStore:
    """单进程互斥的加密本地仓库；项目快照与原件均封存在 AES-GCM Vault 中。"""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir).resolve()
        self.runtime_dir = self.data_dir / "runtime"
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.projects: dict[str, Project] = {}
        self.persistence = VaultPersistence(self.data_dir)
        for project in self.persistence.load_all():
            self.projects[project.id] = project
        for project in list(self.projects.values()):
            self._upgrade_detection(project)
        atexit.register(self.close)
        try:
            os.chmod(self.runtime_dir, 0o700)
        except OSError:
            pass

    def _audit(self, action: str, **fields) -> None:
        append_audit(self.data_dir, action, **fields)

    def audit_tail(self, limit: int = 100) -> list[dict]:
        return read_audit(self.data_dir, limit)

    # ------------------------------------------------------------------ projects
    def create_project(self, name: str | None = None, keywords: list[str] | None = None) -> Project:
        with self._lock:
            pid = "prj_" + uuid.uuid4().hex[:20]
            runtime = self.runtime_dir / pid
            runtime.mkdir(parents=True, exist_ok=False)
            try:
                os.chmod(runtime, 0o700)
            except OSError:
                pass
            project = Project(
                id=pid,
                name=clean_project_name(name),
                keywords=clean_keywords(keywords or []),
                runtime_dir=runtime,
                index_key=secrets.token_bytes(32),
            )
            self.projects[pid] = project
            self.persistence.save_project(project)
            self._audit("project.created", projectId=pid, revision=project.revision)
            return project

    def close(self) -> None:
        """退出时清理仅用于渲染的原件工作副本；Vault 密文与脱敏副本保留。"""
        with self._lock:
            for project in self.projects.values():
                try:
                    self.persistence.seal_sources(project)
                except Exception:
                    pass

    def persistence_status(self) -> dict:
        return {"enabled": True, "cipher": "AES-256-GCM", "keyProtection": "DPAPI" if os.name == "nt" else "restricted-file", "projects": len(self.projects)}

    def get(self, project_id: str) -> Project:
        project = self.projects.get(project_id)
        if project is None:
            raise NotFoundError("项目不存在")
        return project

    def _source_root(self, project: Project) -> Path:
        assert project.runtime_dir is not None
        path = project.runtime_dir / "sources"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _bump(self, project: Project) -> None:
        project.revision += 1
        self.persistence.save_project(project)

    def _upgrade_detection(self, project: Project) -> None:
        """为旧版 Vault 补扫新增的确定性规则，同时保留人工审阅状态。"""

        previous = int(getattr(project, "detection_revision", 0))
        if previous >= CURRENT_DETECTION_REVISION:
            return
        if not project.records:
            project.detection_revision = CURRENT_DETECTION_REVISION
            self.persistence.save_project(project)
            return
        before = sum(len(record.hits) for record in project.records.values())
        self._rebuild_auto_hits(project)
        after = sum(len(record.hits) for record in project.records.values())
        project.detection_revision = CURRENT_DETECTION_REVISION
        self._bump(project)
        self._audit(
            "project.detection_upgraded",
            projectId=project.id,
            fromRevision=previous,
            toRevision=CURRENT_DETECTION_REVISION,
            recordCount=len(project.records),
            hitsBefore=before,
            hitsAfter=after,
            revision=project.revision,
        )

    # ------------------------------------------------------------ entity & hits
    def _assign_alias(self, project: Project, label: str, display_label: str, original: str, alias_override: str | None) -> str:
        if alias_override is not None:
            alias = validate_alias(alias_override, original)
            owner = project.alias_owner.get(alias)
            if owner is not None:
                raise ConflictError("该替换文本已被其他实体使用，请换一个代号", code="ALIAS_TAKEN", status_code=409)
            return alias
        seq = project.label_counters.get(label, 0)
        # 关键词规则的显示名可能包含关键词本身（例如关键词“入口”，显示名“入口标记”）。
        # 自动代号禁止包含原始敏感值；此时从代号显示文本中剥离原值，避免全部候选被拒绝。
        alias_display = display_label
        if original and original in alias_display:
            alias_display = alias_display.replace(original, "").strip(" ·-_—") or "代号"
        for _ in range(10000):
            seq += 1
            candidate = default_alias(alias_display, seq)
            if candidate in project.alias_owner:
                continue
            if original and original in candidate:
                continue
            project.label_counters[label] = seq
            return validate_alias(candidate, original)
        raise AppError("自动代号分配失败：同标签实体过多", code="ALIAS_EXHAUSTED", status_code=409)

    def _ensure_entity(
        self,
        project: Project,
        *,
        label: str,
        display_label: str,
        original: str,
        rule_id: str,
        record_id: str,
        alias_override: str | None = None,
    ) -> Entity:
        key = entity_key(label, original)
        existing = project.entities.get(key)
        if existing is not None:
            if alias_override is not None:
                requested = validate_alias(alias_override, original)
                if requested != existing.alias:
                    owner = project.alias_owner.get(requested)
                    if owner is not None and owner != key:
                        raise ConflictError("该替换文本已被其他实体使用，请换一个代号", code="ALIAS_TAKEN", status_code=409)
                    project.alias_owner.pop(existing.alias, None)
                    existing.alias = requested
                    existing.fixed = True
                    project.alias_owner[requested] = key
            if rule_id and rule_id not in existing.source_rule_ids:
                existing.source_rule_ids.append(rule_id)
            return existing
        alias = self._assign_alias(project, label, display_label, original, alias_override)
        project.entity_counter += 1
        entity = Entity(
            entity_id=f"ent_{project.entity_counter:04d}",
            key=key,
            label=label,
            display_label=display_label,
            original=original,
            alias=alias,
            fixed=alias_override is not None,
            created_at=utc_stamp(),
            source_rule_ids=[rule_id] if rule_id else [],
            first_seen_record=record_id,
        )
        project.entities[key] = entity
        project.entity_by_id[entity.entity_id] = key
        project.alias_owner[alias] = key
        return entity

    def _new_hit(
        self,
        project: Project,
        record: Record,
        unit_text: str,
        candidate: Candidate,
        *,
        status: str | None = None,
        manual: bool = False,
        alias_override: str | None = None,
    ) -> Hit:
        if candidate.start < 0 or candidate.end > len(unit_text) or candidate.end <= candidate.start:
            raise AppError("命中区间不合法", code="INVALID_SPAN", status_code=422)
        original = unit_text[candidate.start : candidate.end]
        if not original:
            raise AppError("命中内容为空", code="INVALID_SPAN", status_code=422)
        entity = self._ensure_entity(
            project,
            label=candidate.label,
            display_label=candidate.display_label,
            original=original,
            rule_id=candidate.rule_id,
            record_id=record.id,
            alias_override=alias_override,
        )
        project.hit_counter += 1
        level = "high" if manual else review_level(candidate)
        resolved_status = status if status is not None else ("accepted" if manual else status_for(candidate))
        hit = Hit(
            id=f"hit_{project.hit_counter:06d}",
            record_id=record.id,
            unit_id=candidate.unit_id,
            start=candidate.start,
            end=candidate.end,
            value=original,
            label=candidate.label,
            display_label=candidate.display_label,
            source="manual" if manual else candidate.source,
            rule_id=candidate.rule_id,
            confidence=candidate.confidence,
            entity_key=entity.key,
            status=resolved_status,
            manual=manual,
            order=project.hit_counter,
            confidence_level=level,
            evidence=("人工标注" if manual else _review_evidence(candidate, level, candidate.display_label)),
        )
        return hit

    def _find_hit(self, project: Project, hit_id: str) -> tuple[Record, Hit]:
        for record in project.records.values():
            hit = record.hits.get(hit_id)
            if hit is not None:
                return record, hit
        raise NotFoundError("命中项不存在")

    # ------------------------------------------------------------------- import
    def add_record(
        self,
        project_id: str,
        *,
        temp_path: Path,
        original_name: str,
        fmt: str,
        relative_path: str | None = None,
    ) -> dict:
        fmt = (fmt or "").lower().lstrip(".")
        if fmt not in SUPPORTED_FORMATS:
            raise AppError("仅支持 PDF、DOCX、XLSX、PPTX、TXT、MD、CSV、图片，及可由本机 Office 转换的 DOC、RTF、XLS、PPT", code="UNSUPPORTED_FORMAT", status_code=415)
        name = Path(original_name or temp_path.name).name
        rel = clean_relative_path(relative_path, name)
        # 以服务端清洗后的相对路径基名为准，避免浏览器提交不一致的展示文件名。
        name = rel.rsplit("/", 1)[-1]
        legacy_warning: str | None = None
        converted_path: Path | None = None
        if fmt in LEGACY_FORMATS:
            source_fmt, fmt = fmt, LEGACY_FORMATS[fmt]
            try:
                converted_path = temp_path.with_name(f"{temp_path.name}.converted.{fmt}")
                convert_legacy_office(temp_path, source_fmt, converted_path)
            except Exception:
                if converted_path is not None:
                    converted_path.unlink(missing_ok=True)
                raise
            # The uploaded binary is only an input to local conversion; the modern copy is analyzed.
            temp_path.unlink(missing_ok=True)
            stem = rel.rsplit(".", 1)[0] if "." in rel.rsplit("/", 1)[-1] else rel
            rel = f"{stem}.{fmt}"
            name = rel.rsplit("/", 1)[-1]
            if source_fmt == "ppt":
                legacy_warning = (
                    "旧版二进制演示文稿 .ppt 已在本机通过 PowerPoint 转为可编辑的 .pptx 后分析；"
                    "导出副本为脱敏 .pptx，可继续编辑文本。转换可能重排复杂版式；"
                    "宏、动画、切换、批注、备注、媒体、图表与嵌入对象不在导出副本中保留。"
                )
            else:
                legacy_warning = (
                    f"旧格式 .{source_fmt} 已在本机通过 Office 转为 .{fmt} 后分析；原始上传文件不改动，"
                    f"导出副本为 .{fmt}，复杂版式、分页及不支持的对象以本机 Office 转换结果为准。"
                )
            temp_path = converted_path
        try:
            size = temp_path.stat().st_size
        except OSError as exc:
            raise AppError("上传文件读取失败", code="UPLOAD_FAILED", status_code=400) from exc
        if size <= 0:
            raise AppError("文件为空", code="EMPTY_FILE", status_code=400)
        if size > MAX_FILE_BYTES:
            raise AppError("单个文件超过 P0 上限（100 MB）", code="FILE_TOO_LARGE", status_code=413)
        digest = hashlib.sha256()
        with open(temp_path, "rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
        sha256 = digest.hexdigest()
        with self._lock:
            project = self.get(project_id)
            duplicate = next((r for r in project.records.values() if r.sha256 == sha256 and r.format == fmt), None)
            if duplicate is not None:
                if converted_path is not None:
                    converted_path.unlink(missing_ok=True)
                return {
                    "duplicate": True,
                    "recordId": duplicate.id,
                    "name": duplicate.name,
                    "reason": "相同内容的文件已导入，已跳过重复项",
                }
            engine = ENGINES[fmt]
            # extract 不改动源文件、不写项目状态；失败时可以直接清理临时上传。
            try:
                extraction = engine.extract(temp_path, display_name=name)
            except Exception:
                if converted_path is not None:
                    converted_path.unlink(missing_ok=True)
                raise
            record_id = "rec_" + uuid.uuid4().hex[:20]
            final_dir = self._source_root(project) / record_id
            final_dir.mkdir(parents=True, exist_ok=False)
            final_path = final_dir / f"source.{fmt}"
            try:
                os.replace(temp_path, final_path)
            except OSError as exc:
                shutil.rmtree(final_dir, ignore_errors=True)
                raise AppError("无法保管导入原件", code="STORAGE_FAILED", status_code=500) from exc
            try:
                os.chmod(final_path, 0o600)
            except OSError:
                pass
            record = Record(
                id=record_id,
                name=name,
                relative_path=rel,
                format=fmt,
                size=size,
                sha256=sha256,
                source_path=final_path,
                extraction=extraction,
                warnings=([legacy_warning] if legacy_warning else []) + list(extraction.warnings),
            )
            # 在提取成功后才分配实体与命中；同一值稳定复用代号。
            scoped_rules = build_rule_scope_map(extraction.units, project.rules)
            for unit in extraction.units:
                allowed = scoped_rules.get(unit.id, set()) if scoped_rules is not None else None
                for candidate in detect_text(unit.text, unit.id, project.keywords, project.rules, allowed_rule_ids=allowed):
                    hit = self._new_hit(project, record, unit.text, candidate)
                    record.hits[hit.id] = hit
            project.records[record.id] = record
            self._bump(project)
            self._audit(
                "record.imported", projectId=project_id, recordId=record.id, format=fmt,
                hitCount=len(record.hits), warningCount=len(record.warnings), revision=project.revision,
            )
            return {
                "duplicate": False,
                "recordId": record.id,
                "name": record.name,
                "format": record.format,
                "warnings": list(record.warnings),
                "hitCount": len(record.hits),
            }

    # ------------------------------------------------------------------ review
    def set_hit_status(self, project_id: str, hit_id: str, accepted: bool) -> None:
        if not isinstance(accepted, bool):
            raise AppError("accepted 需为布尔值", code="INVALID_STATUS", status_code=422)
        self.set_hit_review_status(project_id, hit_id, "accepted" if accepted else "rejected")

    def set_hit_review_status(self, project_id: str, hit_id: str, status: str) -> None:
        """Explicit human review; pending_review is accepted only for undo."""
        if status not in {"accepted", "rejected", "pending_review"}:
            raise AppError("审阅结果只能是接受或排除", code="INVALID_STATUS", status_code=422)
        with self._lock:
            project = self.get(project_id)
            record, hit = self._find_hit(project, hit_id)
            accepted = status == "accepted"
            if hit.manual:
                if accepted:
                    return
                record.hits.pop(hit_id, None)
                record.manual_ids.discard(hit_id)
                self._bump(project)
                return
            new_status = status
            if hit.status != new_status:
                hit.status = new_status
                self._bump(project)
                self._audit(
                    "hit.reviewed", projectId=project_id, recordId=record.id, hitId=hit.id,
                    accepted=accepted, status=new_status, revision=project.revision,
                )

    def review_hits(self, project_id: str, hit_ids: list[str], status: str) -> int:
        """Bulk human decision. Category selection is deliberately not consulted."""
        if status not in {"accepted", "rejected"}:
            raise AppError("审阅结果只能是接受或排除", code="INVALID_STATUS", status_code=422)
        if not isinstance(hit_ids, list) or any(not isinstance(hit_id, str) for hit_id in hit_ids):
            raise AppError("命中项列表格式不正确", code="INVALID_STATUS", status_code=422)
        unique = list(dict.fromkeys(hit_ids))
        if len(unique) > 5000:
            raise AppError("单次最多处理 5000 条命中", code="INVALID_STATUS", status_code=422)
        with self._lock:
            project = self.get(project_id)
            pairs = [(self._find_hit(project, hit_id), hit_id) for hit_id in unique]
            changed = 0
            for (record, hit), hit_id in pairs:
                if hit.manual:
                    if status == "rejected":
                        record.hits.pop(hit_id, None)
                        record.manual_ids.discard(hit_id)
                        changed += 1
                elif hit.status != status:
                    hit.status = status
                    changed += 1
            if changed:
                self._bump(project)
                self._audit(
                    "hit.bulk_reviewed", projectId=project_id,
                    accepted=status == "accepted", changed=changed, revision=project.revision,
                )
            return changed

    def restore_hit_review_statuses(
        self, project_id: str, updates: list[tuple[str, str]]
    ) -> int:
        """Restore previous statuses for undo/redo, including low-confidence suggestions.

        This is deliberately not a human review decision endpoint: suggestion is
        read-only in the normal review UI and can only be restored from local undo
        history. Unknown IDs fail the whole request before any status is changed.
        """
        allowed = {"accepted", "rejected", "pending_review", "suggestion"}
        if not updates or any(status not in allowed for _, status in updates):
            raise AppError("历史状态无效", code="INVALID_STATUS", status_code=422)
        with self._lock:
            project = self.get(project_id)
            pairs = [(self._find_hit(project, hit_id), hit_id, status) for hit_id, status in updates]
            changed = 0
            for (_, hit), _hit_id, status in pairs:
                if hit.manual:
                    continue
                if hit.status != status:
                    hit.status = status
                    changed += 1
            if changed:
                self._bump(project)
                self._audit(
                    "hit.reviews_restored", projectId=project_id,
                    changed=changed, revision=project.revision,
                )
            return changed

    def set_category_selection(self, project_id: str, categories: list[str]) -> None:
        if not isinstance(categories, list) or any(not isinstance(item, str) for item in categories):
            raise AppError("类别选择需为文本列表", code="INVALID_CATEGORIES", status_code=422)
        known = {item["id"] for item in category_catalog()}
        if any(item not in known for item in categories):
            raise AppError("包含未知的脱敏类别", code="INVALID_CATEGORIES", status_code=422)
        normalized = normalize_category_selection(categories)
        with self._lock:
            project = self.get(project_id)
            if list(project.category_selection) == normalized:
                return
            project.category_selection = normalized
            self._bump(project)
            self._audit(
                "project.categories_updated", projectId=project_id,
                enabled=len(normalized), total=len(known), revision=project.revision,
            )

    def set_hit_note(self, project_id: str, hit_id: str, note: str) -> None:
        """保存本机审阅批注；批注不进入导出副本、映射表或审计明文。"""
        if not isinstance(note, str):
            raise AppError("note 需为文本", code="INVALID_NOTE", status_code=422)
        cleaned = note.strip()
        if len(cleaned) > 300:
            raise AppError("批注最多 300 个字符", code="NOTE_TOO_LONG", status_code=422)
        if any(ord(char) < 32 and char not in "\n\t" for char in cleaned):
            raise AppError("批注包含不支持的控制字符", code="INVALID_NOTE", status_code=422)
        with self._lock:
            project = self.get(project_id)
            record, hit = self._find_hit(project, hit_id)
            if hit.note == cleaned:
                return
            hit.note = cleaned
            self._bump(project)
            # 只记录动作与是否非空，不把可能含原文的批注内容写入审计日志。
            self._audit(
                "hit.annotated", projectId=project_id, recordId=record.id, hitId=hit.id,
                hasNote=bool(cleaned), revision=project.revision,
            )

    def add_manual(
        self,
        project_id: str,
        *,
        record_id: str | None = None,
        unit_id: str,
        start: int,
        end: int,
        alias: str | None = None,
    ) -> str:
        if isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, int) or not isinstance(end, int):
            raise AppError("手动标注区间需为整数", code="INVALID_SPAN", status_code=422)
        with self._lock:
            project = self.get(project_id)
            target_record: Record | None = None
            target_unit = None
            candidates_records = (
                [project.records[record_id]] if record_id is not None and record_id in project.records else
                ([] if record_id is not None else list(project.records.values()))
            )
            if record_id is not None and not candidates_records:
                raise NotFoundError("文件记录不存在")
            for record in candidates_records:
                for unit in record.extraction.units:
                    if unit.id == unit_id:
                        target_record, target_unit = record, unit
                        break
                if target_unit is not None:
                    break
            if target_record is None or target_unit is None:
                raise NotFoundError("审阅文本单元不存在")
            if start < 0 or end > len(target_unit.text) or end <= start:
                raise AppError("手动标注区间越界或为空", code="INVALID_SPAN", status_code=422)
            if alias is not None and not isinstance(alias, str):
                raise AppError("替换文本需为字符串", code="INVALID_ALIAS", status_code=422)
            for hit in target_record.hits.values():
                if hit.unit_id == unit_id and hit.manual and _overlaps(hit.start, hit.end, start, end):
                    raise ConflictError("该范围与已存在的手动标注重叠", code="HIT_OVERLAP", status_code=409)
            # 手动标注覆盖已有的自动候选，避免重叠导致半遮蔽。
            overlapping = [
                hit.id
                for hit in target_record.hits.values()
                if not hit.manual and hit.unit_id == unit_id and _overlaps(hit.start, hit.end, start, end)
            ]
            removed_backup = {hid: target_record.hits[hid] for hid in overlapping}
            # 若新手工代号失败，需要恢复命中和实体分配计数器；用简单快照保证原子性。
            entity_snapshot = {
                "entities": dict(project.entities),
                "entity_by_id": dict(project.entity_by_id),
                "alias_owner": dict(project.alias_owner),
                "label_counters": dict(project.label_counters),
                "entity_counter": project.entity_counter,
            }
            try:
                for hid in overlapping:
                    target_record.hits.pop(hid, None)
                candidate = Candidate(
                    unit_id=unit_id,
                    start=start,
                    end=end,
                    label="manual",
                    display_label="手动标注",
                    source="manual",
                    confidence=1.0,
                    rule_id="manual",
                    priority=200,
                )
                hit = self._new_hit(
                    project,
                    target_record,
                    target_unit.text,
                    candidate,
                    status="accepted",
                    manual=True,
                    alias_override=alias,
                )
            except Exception:
                project.entities = entity_snapshot["entities"]
                project.entity_by_id = entity_snapshot["entity_by_id"]
                project.alias_owner = entity_snapshot["alias_owner"]
                project.label_counters = entity_snapshot["label_counters"]
                project.entity_counter = entity_snapshot["entity_counter"]
                target_record.hits.update(removed_backup)
                raise
            target_record.hits[hit.id] = hit
            target_record.manual_ids.add(hit.id)
            self._bump(project)
            self._audit("hit.manually_added", projectId=project_id, recordId=target_record.id, hitId=hit.id, revision=project.revision)
            return hit.id

    def update_alias(self, project_id: str, entity_id: str, alias: str) -> None:
        with self._lock:
            project = self.get(project_id)
            key = project.entity_by_id.get(entity_id)
            if key is None:
                raise NotFoundError("代号实体不存在")
            entity = project.entities[key]
            new_alias = validate_alias(alias, entity.original)
            owner = project.alias_owner.get(new_alias)
            if owner is not None and owner != key:
                raise ConflictError("该替换文本已被其他实体使用，请换一个代号", code="ALIAS_TAKEN", status_code=409)
            if new_alias != entity.alias:
                project.alias_owner.pop(entity.alias, None)
                project.alias_owner[new_alias] = key
                entity.alias = new_alias
                entity.fixed = True
                self._bump(project)
                self._audit("alias.updated", projectId=project_id, entityId=entity_id, revision=project.revision)
            elif not entity.fixed:
                entity.fixed = True
                self._bump(project)

    def set_keywords(self, project_id: str, keywords: list[str]) -> None:
        if not isinstance(keywords, list) or any(not isinstance(k, str) for k in keywords):
            raise AppError("关键词需为文本列表", code="INVALID_KEYWORDS", status_code=422)
        cleaned = clean_keywords(keywords)
        with self._lock:
            project = self.get(project_id)
            if cleaned == project.keywords:
                return
            project.keywords = cleaned
            self._rebuild_auto_hits(project)
            self._bump(project)
            self._audit("keywords.updated", projectId=project_id, keywordCount=len(cleaned), revision=project.revision)

    def _rebuild_auto_hits(self, project: Project) -> None:
        for record in project.records.values():
            manual_hits = [hit for hit in record.hits.values() if hit.manual]
            previous = {
                (hit.unit_id, hit.start, hit.end, hit.entity_key): (hit.status, hit.mode)
                for hit in record.hits.values() if not hit.manual
            }
            rebuilt: dict[str, Hit] = {}
            scoped_rules = build_rule_scope_map(record.extraction.units, project.rules)
            for unit in record.extraction.units:
                manual_spans = [hit for hit in manual_hits if hit.unit_id == unit.id]
                allowed = scoped_rules.get(unit.id, set()) if scoped_rules is not None else None
                for candidate in detect_text(unit.text, unit.id, project.keywords, project.rules, allowed_rule_ids=allowed):
                    if any(_overlaps(candidate.start, candidate.end, m.start, m.end) for m in manual_spans):
                        continue
                    hit = self._new_hit(project, record, unit.text, candidate)
                    old = previous.get((hit.unit_id, hit.start, hit.end, hit.entity_key))
                    if old and old[0] in ("accepted", "rejected", "pending_review", "suggestion"):
                        hit.status = old[0]
                        hit.mode = old[1]
                    rebuilt[hit.id] = hit
            for hit in manual_hits:
                rebuilt[hit.id] = hit
            record.hits = rebuilt
            record.manual_ids = {hit.id for hit in manual_hits}

    def set_rules(self, project_id: str, rules: dict) -> None:
        cleaned = normalize_rules(rules)
        with self._lock:
            project = self.get(project_id)
            if cleaned == project.rules:
                return
            # 规则变更与关键词变更采用同一套可逆策略：重建自动命中并保留人工标注与旧状态。
            # 导入后手工修改不清除来源元数据，由 modified 标记与包内校验和不一致。
            self._commit_rules(
                project, cleaned, reason="手工编辑规则",
                ruleset_meta=copy.deepcopy(getattr(project, "ruleset_meta", None)),
                audit_action="rules.updated",
            )

    def _commit_rules(
        self,
        project: Project,
        rules: dict,
        *,
        reason: str,
        ruleset_meta: dict | None,
        audit_action: str,
        audit_fields: dict | None = None,
    ) -> None:
        old_rules = copy.deepcopy(project.rules)
        old_meta = copy.deepcopy(getattr(project, "ruleset_meta", None))
        old_version = int(getattr(project, "rule_version", 0))
        old_history = copy.deepcopy(getattr(project, "rule_history", []))
        project.rules = rules
        project.ruleset_meta = copy.deepcopy(ruleset_meta)
        project.rule_version = old_version + 1
        try:
            self._rebuild_auto_hits(project)
            entry = {
                "version": project.rule_version,
                "createdAt": utc_stamp(),
                "reason": reason,
                "checksum": rules_config_checksum(rules),
                "rules": copy.deepcopy(rules),
                "ruleset": copy.deepcopy(ruleset_meta),
            }
            project.rule_history = (old_history + [entry])[-MAX_RULE_HISTORY:]
            self._bump(project)
        except Exception:
            project.rules = old_rules
            project.ruleset_meta = old_meta
            project.rule_version = old_version
            project.rule_history = old_history
            try:
                self._rebuild_auto_hits(project)
            except Exception:
                pass
            raise
        fields = {"projectId": project.id, "ruleVersion": project.rule_version}
        if audit_fields:
            fields.update(audit_fields)
        self._audit(audit_action, revision=project.revision, **fields)

    # --------------------------------------------------------------- rulesets
    def export_ruleset(
        self,
        project_id: str,
        *,
        ruleset_id: str | None = None,
        version: str | None = None,
        display_name: str | None = None,
        description: str = "",
    ) -> dict:
        with self._lock:
            project = self.get(project_id)
            payload = build_ruleset(
                project, ruleset_id=ruleset_id, version=version,
                display_name=display_name, description=description,
            )
            self._audit(
                "ruleset.exported", projectId=project.id, rulesetId=payload["ruleset_id"],
                rulesetVersion=payload["version"], checksum=payload["checksum"],
                ruleCount=len(payload["rules"]),
            )
            return payload

    def preview_ruleset_import(self, project_id: str, raw: dict, mode: str = "merge") -> dict:
        with self._lock:
            project = self.get(project_id)
            preview, _payload, _candidate, _meta = build_import_preview(project, raw, mode)
            return preview

    def import_ruleset(
        self,
        project_id: str,
        raw: dict,
        *,
        mode: str = "merge",
        expected_checksum: str | None = None,
        expected_version: str | None = None,
    ) -> Project:
        if mode not in IMPORT_MODES:
            raise AppError("导入模式仅支持 merge 或 replace", code="INVALID_IMPORT_MODE", status_code=422)
        with self._lock:
            project = self.get(project_id)
            preview, payload, candidate, meta = build_import_preview(project, raw, mode)
            if expected_checksum is not None and expected_checksum != payload["checksum"]:
                raise ConflictError("规则包校验和与预览时不一致，请重新预览", code="RULESET_PREVIEW_STALE", status_code=409)
            if expected_version is not None and expected_version != payload["version"]:
                raise ConflictError("规则包版本与预览时不一致，请重新预览", code="RULESET_PREVIEW_STALE", status_code=409)
            if not preview["canApply"] or candidate is None:
                labels = "、".join(str(item.get("label", "")) for item in preview["conflicts"][:5])
                raise ConflictError(f"规则标识已存在且定义不同：{labels}。请更换标识，或选择替换模式。", code="RULESET_CONFLICT", status_code=409)
            changes = preview["changes"]
            self._commit_rules(
                project, candidate, reason=f"导入规则包 {payload['ruleset_id']}@{payload['version']}（{mode}）",
                ruleset_meta=meta, audit_action="ruleset.imported",
                audit_fields={
                    "rulesetId": payload["ruleset_id"], "rulesetVersion": payload["version"],
                    "mode": mode, "checksum": payload["checksum"],
                    "added": len(changes["added"]), "updated": len(changes["updated"]),
                    "removed": len(changes["removed"]),
                },
            )
            return project

    def rollback_rules(self, project_id: str, target_version: int) -> Project:
        with self._lock:
            project = self.get(project_id)
            if not isinstance(target_version, int) or isinstance(target_version, bool) or target_version < 1:
                raise AppError("目标规则版本需为正整数", code="INVALID_RULE_VERSION", status_code=422)
            if target_version == int(getattr(project, "rule_version", 0)):
                return project
            snapshot = next(
                (item for item in getattr(project, "rule_history", []) if int(item.get("version", 0)) == target_version),
                None,
            )
            if snapshot is None:
                raise NotFoundError("目标规则版本不存在或已超出保留范围")
            self._commit_rules(
                project, normalize_rules(snapshot.get("rules")),
                reason=f"回滚到规则版本 v{target_version}",
                ruleset_meta=copy.deepcopy(snapshot.get("ruleset")),
                audit_action="rules.rolled_back",
                audit_fields={"targetVersion": target_version},
            )
            return project

    def set_project_mode(self, project_id: str, mode: str) -> None:
        mode = validate_mode(mode)
        with self._lock:
            project = self.get(project_id)
            if project.mode_default != mode:
                project.mode_default = mode
                self._bump(project)

    def set_embedded_media_policy(self, project_id: str, policy: str) -> None:
        if policy not in {"strip", "redact"}:
            raise AppError("内嵌媒体导出策略仅支持 strip 或 redact", code="INVALID_EXPORT_POLICY", status_code=422)
        with self._lock:
            project = self.get(project_id)
            if getattr(project, "embedded_media_policy", "strip") != policy:
                project.embedded_media_policy = policy
                self._bump(project)
                self._audit("exportOptions.updated", projectId=project_id, revision=project.revision)

    def update_entity_mode(self, project_id: str, entity_id: str, mode: str | None) -> None:
        if mode is not None:
            mode = validate_mode(mode)
        with self._lock:
            project = self.get(project_id)
            key = project.entity_by_id.get(entity_id)
            if key is None:
                raise NotFoundError("代号实体不存在")
            entity = project.entities[key]
            if entity.mode != mode:
                entity.mode = mode
                self._bump(project)

    def update_hit_mode(self, project_id: str, hit_id: str, mode: str | None) -> None:
        if mode is not None:
            mode = validate_mode(mode)
        with self._lock:
            project = self.get(project_id)
            _, hit = self._find_hit(project, hit_id)
            if hit.mode != mode:
                hit.mode = mode
                self._bump(project)

    # ------------------------------------------------------------ export/restore
    def export(self, project_id: str, *, progress=None, cancel=None) -> dict:
        from .export import export_project, export_report
        from ..domain.task_control import cancellation_scope

        with self._lock:
            project = self.get(project_id)
            for record in project.records.values():
                if not record.source_path.is_file():
                    if not self.persistence.materialize_source(project, record):
                        raise AppError("项目中缺少可封存的原件，无法导出", code="SOURCE_MISSING", status_code=409)
            try:
                with cancellation_scope(cancel):
                    export = export_project(project, progress=progress, cancel=cancel)
                self.persistence.save_project(project)
            finally:
                self.persistence.seal_sources(project)
            self._audit(
                "export.created", projectId=project_id, exportId=export.id, revision=project.revision,
                fileCount=len(export.files), entityCount=len(export.mapping.get("entities", [])),
                warningCount=len(export.warnings),
            )
            return {
                "exportId": export.id,
                "revision": project.revision,
                "directory": str(export.directory),
                "redactedDirectory": str(export.redacted_dir),
                "mappingPath": str(export.mapping_path),
                "manifestPath": str(export.manifest_path),
                "files": [
                    {
                        "recordId": f.record_id,
                        "name": f.name,
                        "relativePath": f.relative_path,
                        "format": f.format,
                        "size": f.size,
                        "sha256": f.sha256,
                        "warnings": list(f.warnings),
                    }
                    for f in export.files
                ],
                "warnings": list(export.warnings),
                "entityCount": len(export.mapping.get("entities", [])),
                "report": export_report(export),
            }

    def restore(self, project_id: str, text: str, export_id: str | None = None) -> dict:
        from .export import restore_text

        if not isinstance(text, str):
            raise AppError("待还原内容需为文本", code="INVALID_TEXT", status_code=422)
        if len(text) > 20_000_000:
            raise AppError("待还原文本超过 P0 上限", code="TEXT_TOO_LARGE", status_code=413)
        with self._lock:
            project = self.get(project_id)
            result = restore_text(project, text, export_id)
            used = result.get("usedAliases", 0)
            self._audit(
                "text.restored", projectId=project_id, exportId=export_id or project.last_export_id,
                chars=len(text), replaced=int(result.get("replaced", 0)),
                usedAliases=int(used) if isinstance(used, int) else len(used),
            )
            return result

    def last_export(self, project_id: str) -> ExportRecord | None:
        project = self.get(project_id)
        if project.last_export_id is None:
            return None
        return project.exports.get(project.last_export_id)
