from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import unicodedata
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timezone

from ..domain.aliases import redacted_value, subject_key
from ..domain.categories import category_for
from ..domain.contracts import ExportFile, ExportRecord, Project, Record
from ..domain.errors import AppError, ConflictError
from ..domain.ruleset import rules_audit_payload
from ..engines import RedactionEdit
from .store import ENGINES
from .review_plan import build_review_plan


TaskProgress = Callable[[int, int, str], None]
TaskCancelled = Callable[[], bool]
REPORT_SCHEMA = "offline-docmask/export-report/1"
REPORT_VERSION = 2
_MODES = ("alias", "partial", "full", "blank")


def _file_digest(path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def _write_private_json(path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    with open(path, "wb") as handle:
        handle.write(data)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _effective_mode(project: Project, entity, hit) -> str:
    return hit.mode or entity.mode or project.mode_default or "alias"


def _mode_counts() -> dict[str, int]:
    return {mode: 0 for mode in _MODES}


def export_report(export: ExportRecord) -> dict | None:
    """读取私有导出摘要；旧导出没有摘要时返回 None，不重新读取任何原件。"""

    path = export.manifest_path.parent / "report.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != REPORT_SCHEMA:
        return None
    return data


def _normalise_semantic(text: str) -> str:
    value = unicodedata.normalize("NFKC", text)
    return re.sub(r"[\s\u200b-\u200f\ufeff]+", "", value)


def _semantic_recheck(
    engine,
    record: Record,
    dest,
    originals: list[str],
    expected_units: dict[str, str],
) -> dict:
    """Reparse the rendered artifact and scan its visible units once more.

    This is deliberately independent from the renderer's in-memory plan: a
    successful write alone is not evidence that the artifact is safe.  Any
    parse error or surviving accepted original fails the whole atomic export.
    """
    try:
        reparsed = engine.extract(dest, display_name=record.name)
        output_text = "\n".join(unit.text or "" for unit in reparsed.units)
        normalised_output = _normalise_semantic(output_text)
        normalised_expected = _normalise_semantic("\n".join(expected_units.values()))
        if normalised_expected and not normalised_output:
            raise ValueError("重新解析后未找到可见文本")
        surviving: list[str] = []
        checked = 0
        for value in originals:
            needle = _normalise_semantic(value)
            if not needle:
                continue
            checked += 1
            # Rejected occurrences (or an unmarked duplicate of a manually
            # marked value) are legitimately present in the approved expected
            # text.  Compare occurrence counts: a renderer that failed to
            # replace an accepted occurrence produces more copies in the
            # re-parsed artifact than in the reviewed expectation.
            if normalised_output.count(needle) > normalised_expected.count(needle):
                surviving.append(value)
        if surviving:
            raise ValueError(f"语义复扫仍发现 {len(surviving)} 个已接受原值")
    except AppError:
        raise
    except Exception as exc:
        raise AppError(
            f"输出重新解析/语义复扫失败：{exc}", code="EXPORT_SEMANTIC_RECHECK_FAILED", status_code=422
        ) from exc
    return {
        "status": "passed",
        "parser": reparsed.adapter,
        "units": len(reparsed.units),
        "checkedOriginals": checked,
        "survivingOriginals": 0,
    }


def preview_redaction(project: Project, record: Record) -> dict:
    """按当前勾选、别名与模式在内存中计算导出后的文本。

    与 export_project 共用 redacted_value；不写文件、不回写项目，也不返回
    随嵌入载体移除的 OCR 单元原文。
    """

    units = record.units_by_id()
    edits_by_unit: dict[str, list[tuple[int, int, str]]] = {}
    counts = {"replaced": 0, "retained": 0, "disabledCategory": 0, "removedWithCarrier": 0, "manualReplaced": 0}
    modes = _mode_counts()
    removed_units: set[str] = set()
    in_place_media = (
        record.format in {"docx", "pptx"}
        and getattr(project, "embedded_media_policy", "strip") == "redact"
    )
    for hit in sorted(record.hits.values(), key=lambda h: (h.start, h.order)):
        unit = units.get(hit.unit_id)
        if unit is None:
            continue
        if unit.meta.get("removedOnExport") and not in_place_media:
            counts["removedWithCarrier"] += 1
            removed_units.add(unit.id)
            continue
        if hit.status != "accepted":
            counts["retained"] += 1
            continue
        if category_for(hit.label, hit.source) not in project.category_selection:
            counts["retained"] += 1
            counts["disabledCategory"] += 1
            continue
        entity = project.entities.get(hit.entity_key)
        if entity is None or hit.end > len(unit.text) or unit.text[hit.start : hit.end] != hit.value:
            raise AppError("脱敏预览计划与当前文本不一致，请刷新后重试", code="EXPORT_PLAN_INVALID", status_code=422)
        mode = _effective_mode(project, entity, hit)
        replacement = redacted_value(hit.value, entity.alias, mode)
        edits_by_unit.setdefault(unit.id, []).append((hit.start, hit.end, replacement))
        counts["replaced"] += 1
        modes[mode] += 1
        if hit.manual:
            counts["manualReplaced"] += 1

    result_units: list[dict] = []
    for unit in record.extraction.units:
        if unit.meta.get("removedOnExport") and not in_place_media:
            result_units.append(
                {"id": unit.id, "kind": unit.kind, "label": unit.label, "text": "", "omitted": True, "removedOnExport": True}
            )
            continue
        edits = sorted(edits_by_unit.get(unit.id, []), key=lambda e: (e[0], e[1]))
        cursor = 0
        pieces: list[str] = []
        for start, end, replacement in edits:
            if start < cursor:
                raise AppError("脱敏预览计划存在重叠区间，请刷新后重试", code="EXPORT_PLAN_INVALID", status_code=422)
            pieces.append(unit.text[cursor:start])
            pieces.append(replacement)
            cursor = end
        pieces.append(unit.text[cursor:])
        result_units.append(
            {"id": unit.id, "kind": unit.kind, "label": unit.label, "text": "".join(pieces), "omitted": False, "removedOnExport": False}
        )
    return {
        "recordId": record.id,
        "revision": project.revision,
        "units": result_units,
        "summary": {
            **counts,
            "modes": modes,
            "removedUnits": len(removed_units),
            "unitsRendered": sum(1 for unit in result_units if not unit["omitted"]),
        },
    }


def _make_report(
    project: Project,
    export_id: str,
    created_at: str,
    file_metrics: list[dict],
    by_label: Counter,
    warnings: list[str],
    entity_count: int,
    verification: dict | None = None,
) -> dict:
    totals = {
        "files": len(file_metrics),
        "hits": sum(int(item["hitCount"]) for item in file_metrics),
        "replaced": sum(int(item["replaced"]) for item in file_metrics),
        "retained": sum(int(item["retained"]) for item in file_metrics),
        "removedWithCarrier": sum(int(item["removedWithCarrier"]) for item in file_metrics),
        "manualReplaced": sum(int(item["manualReplaced"]) for item in file_metrics),
        "modes": _mode_counts(),
    }
    media_policy = getattr(project, "embedded_media_policy", "strip")
    for item in file_metrics:
        for mode in _MODES:
            totals["modes"][mode] += int(item["modes"].get(mode, 0))
    non_reversible = totals["modes"]["partial"] + totals["modes"]["full"] + totals["modes"]["blank"]
    risks: list[dict] = []

    def add_risk(code: str, severity: str, title: str, detail: str, count: int) -> None:
        risks.append({"code": code, "severity": severity, "title": title, "detail": detail, "count": count})

    if totals["retained"] > 0:
        add_risk(
            "RETAINED_TEXT",
            "high",
            "副本仍含人工保留的原文",
            f"{totals['retained']} 处命中按人工选择保留，脱敏副本中仍是原文；对外发送前请逐项复核。",
            totals["retained"],
        )
        if totals["replaced"] == 0:
            add_risk(
                "NO_ACTIVE_REPLACEMENT",
                "high",
                "本次没有产生任何替换",
                "所有可导出命中均被保留，请确认这是预期操作。",
                totals["retained"],
            )
    if totals["removedWithCarrier"] > 0:
        add_risk(
            "MEDIA_CARRIER_REMOVED",
            "info",
            "部分命中随媒体载体一并移除",
            f"{totals['removedWithCarrier']} 处命中位于嵌入图片或多媒体中；导出时已移除对应载体，不会出现在副本中。",
            totals["removedWithCarrier"],
        )
    if non_reversible > 0:
        detail_parts = []
        if totals["modes"]["partial"]:
            detail_parts.append(f"部分遮蔽 {totals['modes']['partial']} 处")
        if totals["modes"]["full"]:
            detail_parts.append(f"完全遮盖 {totals['modes']['full']} 处")
        if totals["modes"]["blank"]:
            detail_parts.append(f"直接删除 {totals['modes']['blank']} 处")
        add_risk(
            "NON_REVERSIBLE_REDACTIONS",
            "info",
            "含不可逆脱敏",
            "；".join(detail_parts) + "。这些位置不写入代号映射，不能通过还原恢复原文。",
            non_reversible,
        )
    if totals["manualReplaced"] > 0:
        add_risk(
            "MANUAL_MARKS_INCLUDED",
            "info",
            "含人工补标",
            f"{totals['manualReplaced']} 处替换来自人工补标，建议抽检补标边界。",
            totals["manualReplaced"],
        )
    if warnings:
        add_risk(
            "FORMAT_BOUNDARIES",
            "info",
            "存在格式边界提示",
            f"共有 {len(warnings)} 条提示，涉及已清除的元数据、按处理方式移除的格式载体或保留项，请结合导出提示查看。",
            len(warnings),
        )
    severity_rank = {"high": 0, "medium": 1, "info": 2}
    risks.sort(key=lambda item: (severity_rank.get(item["severity"], 9), item["code"]))
    if totals["retained"]:
        share_label = f"有 {totals['retained']} 处保留原文，对外发送前请复核"
    elif totals["replaced"]:
        share_label = "可导出的命中已完成替换；发送前请结合提示复核"
    elif totals["removedWithCarrier"]:
        share_label = "命中仅位于已移除的媒体载体中"
    else:
        share_label = "本次没有需要替换的命中"
    verification = verification or {"status": "passed", "records": []}
    semantic_passed = all(item.get("semantic", {}).get("status") == "passed" for item in verification.get("records", []))
    safe = totals["retained"] == 0 and totals["replaced"] > 0 and verification.get("status") == "passed" and semantic_passed
    if not safe and totals["retained"] == 0:
        # Legacy reports used to infer safety solely from replacement counts.
        # Keep the top-level field conservative and explain why when a new
        # report cannot establish full coverage.
        if verification.get("status") != "passed":
            share_label = "输出尚未通过安全复核，不能直接对外发送"
        elif totals["replaced"] == 0:
            share_label = "本次没有可验证的脱敏替换，请人工确认后再共享"
        else:
            share_label = "复核未全部通过，对外发送前请人工检查"
    return {
        "schema": REPORT_SCHEMA,
        "report_version": REPORT_VERSION,
        "projectId": project.id,
        "exportId": export_id,
        "createdAt": created_at,
        "revision": project.revision,
        "totals": totals,
        "entityCount": entity_count,
        "files": file_metrics,
        "byLabel": [{"label": label, "count": count} for label, count in sorted(by_label.items(), key=lambda item: (-item[1], item[0]))],
        "risks": risks,
        "safeForExternalAI": safe,
        "shareLabel": share_label,
        "embeddedMediaPolicy": media_policy,
        "rules": rules_audit_payload(project),
        "verification": verification,
    }


def _build_mapping(project: Project) -> dict:
    used_keys: set[str] = set()
    accepted_rule_ids: dict[str, list[str]] = {}
    for record in project.records.values():
        for hit in record.hits.values():
            entity = project.entities.get(hit.entity_key)
            if hit.status != "accepted" or category_for(hit.label, hit.source) not in project.category_selection or entity is None or _effective_mode(project, entity, hit) != "alias":
                continue
            used_keys.add(hit.entity_key)
            rules = accepted_rule_ids.setdefault(hit.entity_key, [])
            if hit.rule_id and hit.rule_id not in rules:
                rules.append(hit.rule_id)
    entities_payload: list[dict] = []
    used_entities = sorted(
        (project.entities[key] for key in used_keys if key in project.entities),
        key=lambda e: e.entity_id,
    )
    for entity in used_entities:
        rule_ids = accepted_rule_ids.get(entity.key) or list(entity.source_rule_ids)
        entities_payload.append(
            {
                "entityId": entity.entity_id,
                "subjectKey": subject_key(project.index_key, entity.label, entity.original),
                "label": entity.label,
                "displayLabel": entity.display_label,
                "originalRef": f"vault://project/{project.id}/entities/{entity.entity_id}",
                "mainAlias": entity.alias,
                "variants": [entity.alias],
                "fixedAlias": bool(entity.fixed),
                "mode": "alias",
                "sourceRuleIds": rule_ids,
                "firstSeenRecord": entity.first_seen_record,
                "createdAt": entity.created_at,
            }
        )
    return {
        "schema": "lm.alias-map/1",
        "projectId": project.id,
        "revision": project.revision,
        "hideAliasVariantsOnExport": True,
        "entities": entities_payload,
        "conflicts": [],
    }


def _check_task_cancelled(cancel: TaskCancelled | None) -> None:
    if cancel is not None and cancel():
        raise AppError("导出任务已取消；临时副本已清理，未发布新版本", code="TASK_CANCELLED", status_code=409)


def export_project(
    project: Project,
    *,
    progress: TaskProgress | None = None,
    cancel: TaskCancelled | None = None,
) -> ExportRecord:
    if not project.records:
        raise AppError("项目中没有可导出的文件", code="NOTHING_TO_EXPORT", status_code=409)
    plan = build_review_plan(project)
    if not plan["summary"]["canExport"]:
        blockers = plan["summary"]["blockers"]
        detail = "；".join(item["title"] for item in blockers[:3]) or "请完成导出前检查"
        raise AppError(
            f"导出前检查未通过：{detail}", code="EXPORT_PRECHECK_FAILED", status_code=409
        )
    _check_task_cancelled(cancel)
    assert project.runtime_dir is not None
    export_id = "exp_" + uuid.uuid4().hex[:20]
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    export_root = project.runtime_dir / "exports"
    export_root.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(export_root, 0o700)
    except OSError:
        pass
    staging_dir = export_root / f".staging-{export_id}"
    staging_redacted = staging_dir / "redacted"
    staging_private = staging_dir / "_private"
    staging_redacted.mkdir(parents=True, exist_ok=False)
    staging_private.mkdir(parents=True, exist_ok=False)
    for directory in (staging_dir, staging_redacted, staging_private):
        try:
            os.chmod(directory, 0o700)
        except OSError:
            pass
    final_dir = export_root / export_id
    files: list[ExportFile] = []
    mapping_eligible: dict[str, bool] = {}
    warnings: list[str] = []
    file_metrics: list[dict] = []
    verification_records: list[dict] = []
    by_label: Counter = Counter()
    mapping = _build_mapping(project)
    media_policy = getattr(project, "embedded_media_policy", "strip")
    total_records = len(project.records)
    if progress is not None:
        progress(0, total_records, "准备脱敏副本")
    try:
        for index, record in enumerate(project.records.values()):
            _check_task_cancelled(cancel)
            if progress is not None:
                progress(index, total_records, f"正在物理脱敏并验证：{record.relative_path}")
            units = record.units_by_id()
            edits_by_unit: dict[str, list[RedactionEdit]] = {}
            originals: set[str] = set()
            rejected_counts: dict[str, int] = {}
            metrics = {
                "recordId": record.id,
                "name": record.name,
                "relativePath": record.relative_path,
                "format": record.format,
                "hitCount": len(record.hits),
                "replaced": 0,
                "retained": 0,
                "removedWithCarrier": 0,
                "manualReplaced": 0,
                "modes": _mode_counts(),
            }
            in_place_media = record.format in {"docx", "pptx"} and media_policy == "redact"
            for hit in sorted(record.hits.values(), key=lambda h: h.order):
                candidate_unit = units.get(hit.unit_id)
                if candidate_unit is not None and candidate_unit.meta.get("removedOnExport") and not in_place_media:
                    # OCR units from embedded media are review-only: every media carrier is stripped
                    # from the exported copy, so neither accepted nor retained hits appear there.
                    metrics["removedWithCarrier"] += 1
                    continue
                if hit.status != "accepted":
                    rejected_counts[hit.value] = rejected_counts.get(hit.value, 0) + 1
                    metrics["retained"] += 1
                    continue
                if category_for(hit.label, hit.source) not in project.category_selection:
                    rejected_counts[hit.value] = rejected_counts.get(hit.value, 0) + 1
                    metrics["retained"] += 1
                    continue
                entity = project.entities.get(hit.entity_key)
                unit = units.get(hit.unit_id)
                if entity is None or unit is None:
                    raise AppError("导出计划引用了缺失的实体或文本单元", code="EXPORT_PLAN_INVALID", status_code=422)
                if hit.end > len(unit.text) or unit.text[hit.start : hit.end] != hit.value:
                    raise AppError("导出计划与原始文本偏移不一致", code="EXPORT_PLAN_INVALID", status_code=422)
                mode = _effective_mode(project, entity, hit)
                edits_by_unit.setdefault(hit.unit_id, []).append(
                    RedactionEdit(start=hit.start, end=hit.end, alias=redacted_value(hit.value, entity.alias, mode))
                )
                metrics["replaced"] += 1
                metrics["modes"][mode] += 1
                if hit.manual:
                    metrics["manualReplaced"] += 1
                by_label[hit.display_label or hit.label or "未分类"] += 1
                if mode == "alias":
                    mapping_eligible[record.id] = True
                originals.add(hit.value)
            for unit_edits in edits_by_unit.values():
                unit_edits.sort(key=lambda e: (e.start, e.end))
                cursor = 0
                for edit in unit_edits:
                    if edit.start < cursor:
                        raise AppError("导出计划存在重叠区间", code="EXPORT_PLAN_INVALID", status_code=422)
                    cursor = edit.end
            # 人工取消的是“这一处命中”，不是整个值：同一敏感值在其他位置仍可脱敏。
            # 全局零残留校验只覆盖被完整移除的值；部分保留的值改由逐单元/计数校验。
            allowed_originals: dict[str, int] = {}
            for value, count in rejected_counts.items():
                if value in originals:
                    originals.discard(value)
                    allowed_originals[value] = count
            expected_units: dict[str, str] = {}
            replaced_originals: set[str] = set(originals)
            for unit in record.extraction.units:
                if unit.meta.get("removedOnExport"):
                    continue
                unit_edits = edits_by_unit.get(unit.id, [])
                if not unit_edits:
                    expected_units[unit.id] = unit.text
                    continue
                pieces: list[str] = []
                cursor = 0
                for edit in unit_edits:
                    pieces.append(unit.text[cursor : edit.start])
                    pieces.append(edit.alias)
                    cursor = edit.end
                pieces.append(unit.text[cursor:])
                expected_units[unit.id] = "".join(pieces)
            engine = ENGINES[record.format]
            dest = staging_redacted / record.relative_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            if in_place_media:
                engine.render(
                    record.source_path,
                    dest,
                    edits_by_unit=edits_by_unit,
                    media_policy=media_policy,
                    unit_meta={unit.id: unit.meta for unit in record.extraction.units},
                )
            else:
                engine.render(record.source_path, dest, edits_by_unit=edits_by_unit)
            engine.verify(
                record.source_path,
                dest,
                originals=sorted(originals),
                expected_units=expected_units,
                allowed_originals=allowed_originals or None,
            **({"media_policy": media_policy} if record.format in {"docx", "pptx"} else {}),
            )
            semantic = _semantic_recheck(engine, record, dest, sorted(replaced_originals), expected_units)
            verification_records.append(
                {"recordId": record.id, "status": "passed", "semantic": semantic}
            )
            if rejected_counts:
                warnings.append(
                    f"{record.relative_path}：人工保留了 {sum(rejected_counts.values())} 处命中未脱敏，副本中仍含对应原文。"
                )
            size, sha256 = _file_digest(dest)
            try:
                os.chmod(dest, 0o600)
            except OSError:
                pass
            files.append(
                ExportFile(
                    record_id=record.id,
                    name=record.name,
                    relative_path=record.relative_path,
                    stored_path=dest,
                    size=size,
                    sha256=sha256,
                    format=record.format,
                    warnings=list(record.warnings),
                )
            )
            warnings.extend(f"{record.relative_path}：{warning}" for warning in record.warnings)
            file_metrics.append(metrics)
            if progress is not None:
                progress(index + 1, total_records, f"已完成：{record.relative_path}")
        _check_task_cancelled(cancel)
        if progress is not None:
            progress(total_records, total_records, "写入私有映射并发布")
        _write_private_json(staging_private / "alias-map.json", mapping)
        rules_audit = rules_audit_payload(project)
        verification = {"status": "passed", "records": verification_records}
        report = _make_report(
            project, export_id, created_at, file_metrics, by_label, warnings,
            len(mapping.get("entities", [])), verification,
        )
        _write_private_json(staging_private / "report.json", report)
        manifest = {
            "schema": "offline-docmask/export-manifest/1",
            "exportId": export_id,
            "projectId": project.id,
            "createdAt": created_at,
            "revision": project.revision,
            "verified": True,
            "reportVersion": REPORT_VERSION,
            "verification": verification,
            "reportSchema": REPORT_SCHEMA,
            "rules": {
                "version": rules_audit["version"],
                "checksum": rules_audit["checksum"],
                "ruleset": rules_audit["ruleset"],
            },
            "files": [
                {
                    "recordId": f.record_id,
                    "format": f.format,
                    "size": f.size,
                    "sha256": f.sha256,
                    "mappingEligible": bool(mapping_eligible.get(f.record_id, False)),
                    "warningCount": len(f.warnings),
                }
                for f in files
            ],
        }
        _write_private_json(staging_private / "manifest.json", manifest)
        _check_task_cancelled(cancel)
        # 所有文件都渲染并独立验证通过后，才原子发布最终导出目录。
        os.rename(staging_dir, final_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    final_redacted = final_dir / "redacted"
    final_private = final_dir / "_private"
    for export_file in files:
        export_file.stored_path = final_redacted / export_file.relative_path
    export_record = ExportRecord(
        id=export_id,
        project_id=project.id,
        created_at=created_at,
        directory=final_dir,
        redacted_dir=final_redacted,
        mapping_path=final_private / "alias-map.json",
        manifest_path=final_private / "manifest.json",
        files=files,
        warnings=warnings,
        mapping=mapping,
    )
    project.exports[export_id] = export_record
    project.last_export_id = export_id
    return export_record


def restore_text(project: Project, text: str, export_id: str | None = None) -> dict:
    target_export_id = export_id or project.last_export_id
    if not target_export_id:
        raise ConflictError("请先完成一次导出，生成代号映射后再还原", code="NO_EXPORT", status_code=409)
    export = project.exports.get(target_export_id)
    if export is None:
        raise ConflictError("指定的导出记录不存在", code="NO_EXPORT", status_code=409)
    alias_to_original: dict[str, str] = {}
    for item in export.mapping.get("entities", []):
        entity_id = item.get("entityId")
        key = project.entity_by_id.get(entity_id or "")
        entity = project.entities.get(key or "")
        alias = item.get("mainAlias")
        if entity is None or not isinstance(alias, str) or not alias:
            raise AppError("代号映射与项目 Vault 不一致", code="MAPPING_INVALID", status_code=500)
        existing = alias_to_original.get(alias)
        if existing is not None and existing != entity.original:
            raise AppError("代号映射含冲突别名", code="MAPPING_INVALID", status_code=500)
        alias_to_original[alias] = entity.original
    if not alias_to_original:
        return {"text": text, "replaced": 0, "exportId": target_export_id, "usedAliases": 0}
    aliases = sorted(alias_to_original, key=lambda a: (-len(a), a))
    pattern = re.compile("|".join(re.escape(alias) for alias in aliases))
    counts: dict[str, int] = {}

    def _replace(match: re.Match[str]) -> str:
        alias = match.group(0)
        counts[alias] = counts.get(alias, 0) + 1
        return alias_to_original[alias]

    restored = pattern.sub(_replace, text)
    return {
        "text": restored,
        "replaced": sum(counts.values()),
        "exportId": target_export_id,
        "usedAliases": len(counts),
    }
