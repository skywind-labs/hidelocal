from __future__ import annotations

import json
from collections import Counter

from ..domain.categories import category_catalog, category_for
from ..domain.contracts import Entity, ExportRecord, Project, Record
from ..domain.rule_dsl import normalize_rules
from ..domain.rules import builtin_rule_catalog
from ..domain.ruleset import rules_meta_payload


def entity_payload(project: Project, entity: Entity) -> dict:
    accepted = 0
    total = 0
    for record in project.records.values():
        for hit in record.hits.values():
            if hit.entity_key == entity.key:
                total += 1
                if hit.status == "accepted":
                    accepted += 1
    return {
        "entityId": entity.entity_id,
        "label": entity.label,
        "displayLabel": entity.display_label,
        "original": entity.original,
        "alias": entity.alias,
        "fixed": bool(entity.fixed),
        "mode": entity.mode,
        "createdAt": entity.created_at,
        "sourceRuleIds": list(entity.source_rule_ids),
        "hitCount": total,
        "acceptedCount": accepted,
    }


def export_payload(export: ExportRecord) -> dict:
    report = None
    try:
        candidate = json.loads((export.manifest_path.parent / "report.json").read_text(encoding="utf-8"))
        if isinstance(candidate, dict) and candidate.get("schema") == "offline-docmask/export-report/1":
            report = candidate
    except (OSError, ValueError):
        pass
    return {
        "exportId": export.id,
        "createdAt": export.created_at,
        "revision": export.mapping.get("revision"),
        "directory": str(export.directory),
        "redactedDirectory": str(export.redacted_dir),
        "mappingPath": str(export.mapping_path),
        "manifestPath": str(export.manifest_path),
        "entityCount": len(export.mapping.get("entities", [])),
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
        "report": report,
    }


def project_payload(project: Project) -> dict:
    records = []
    total_hits = 0
    accepted = 0
    rejected = 0
    manual = 0
    pending = 0
    suggestions = 0
    categories = {item["id"]: {**item, "total": 0, "accepted": 0, "pending": 0, "suggestion": 0, "rejected": 0, "selected": item["id"] in project.category_selection} for item in category_catalog()}
    for record in project.records.values():
        counts = Counter(hit.status for hit in record.hits.values())
        record_total = len(record.hits)
        record_accepted = counts.get("accepted", 0)
        record_manual = sum(1 for hit in record.hits.values() if hit.manual)
        total_hits += record_total
        accepted += record_accepted
        rejected += counts.get("rejected", 0)
        pending += counts.get("pending_review", 0)
        suggestions += counts.get("suggestion", 0)
        manual += record_manual
        for hit in record.hits.values():
            bucket = categories.setdefault(category_for(hit.label, hit.source), {})
            bucket["total"] = bucket.get("total", 0) + 1
            if hit.status == "accepted":
                bucket["accepted"] = bucket.get("accepted", 0) + 1
            elif hit.status == "pending_review":
                bucket["pending"] = bucket.get("pending", 0) + 1
            elif hit.status == "suggestion":
                bucket["suggestion"] = bucket.get("suggestion", 0) + 1
            elif hit.status == "rejected":
                bucket["rejected"] = bucket.get("rejected", 0) + 1
        records.append(
            {
                "recordId": record.id,
                "name": record.name,
                "relativePath": record.relative_path,
                "format": record.format,
                "size": record.size,
                "sha256": record.sha256,
                "unitCount": len(record.extraction.units),
                "hitCount": record_total,
                "acceptedCount": record_accepted,
                "rejectedCount": counts.get("rejected", 0),
                "pendingCount": counts.get("pending_review", 0),
                "suggestionCount": counts.get("suggestion", 0),
                "manualCount": record_manual,
                "warnings": list(record.warnings),
                "coverage": dict(record.extraction.coverage),
                "adapter": record.extraction.adapter,
            }
        )
    exports = [export_payload(exp) for exp in reversed(list(project.exports.values()))]
    stats = {
        "files": len(records),
        "hits": total_hits,
        "accepted": accepted,
        "rejected": rejected,
        "manual": manual,
    }
    # Keep the legacy payload compact for fully accepted/rejected projects;
    # expose the V2 queues whenever they contain work awaiting attention.
    if pending:
        stats["pending"] = pending
    if suggestions:
        stats["suggestions"] = suggestions
    return {
        "id": project.id,
        "name": project.name,
        "createdAt": project.created_at,
        "revision": project.revision,
        "keywords": list(project.keywords),
        "modeDefault": project.mode_default,
        "rules": project.rules,
        "rulesMeta": rules_meta_payload(project),
        "ruleCatalog": builtin_rule_catalog(normalize_rules(project.rules)),
        "embeddedMediaPolicy": getattr(project, "embedded_media_policy", "strip"),
        "categoryCatalog": category_catalog(),
        "categorySelection": list(project.category_selection),
        "categoryStats": list(categories.values()),
        "persistence": {"enabled": True, "cipher": "AES-256-GCM"},
        "records": records,
        "entities": [entity_payload(project, e) for e in project.entities.values() if _entity_in_use(project, e.key)],
        "stats": stats,
        "exports": exports,
        "lastExportId": project.last_export_id,
    }


def _entity_in_use(project: Project, key: str) -> bool:
    return any(hit.entity_key == key for record in project.records.values() for hit in record.hits.values())


def record_detail(project: Project, record: Record) -> dict:
    units = record.extraction.units
    unit_order = {unit.id: index for index, unit in enumerate(units)}
    hits_payload = []
    unit_by_id = record.units_by_id()
    for hit in sorted(record.hits.values(), key=lambda h: (unit_order.get(h.unit_id, 0), h.start, h.order)):
        entity = project.entities.get(hit.entity_key)
        unit = unit_by_id.get(hit.unit_id)
        context = ""
        if unit is not None:
            left = max(0, hit.start - 24)
            right = min(len(unit.text), hit.end + 24)
            context = unit.text[left:right].replace("\n", " ").replace("\r", " ")
        enabled = category_for(hit.label, hit.source) in project.category_selection
        hits_payload.append(
            {
                "id": hit.id,
                "recordId": record.id,
                "unitId": hit.unit_id,
                "start": hit.start,
                "end": hit.end,
                "value": hit.value,
                "label": hit.label,
                "displayLabel": hit.display_label,
                "source": hit.source,
                "ruleId": hit.rule_id,
                "confidence": hit.confidence,
                "confidenceLevel": getattr(hit, "confidence_level", "high"),
                "evidence": getattr(hit, "evidence", ""),
                "category": category_for(hit.label, hit.source),
                "context": context,
                "entityId": entity.entity_id if entity else None,
                "alias": entity.alias if entity else "",
                "accepted": hit.status == "accepted",
                "status": hit.status,
                "detailStatus": "disabled" if hit.status == "accepted" and not enabled else hit.status,
                "enabled": enabled,
                "manual": bool(hit.manual),
                "mode": hit.mode,
                "note": hit.note,
                "effectiveMode": (hit.mode or (entity.mode if entity else None) or project.mode_default or "alias"),
            }
        )
    return {
        "record": {
            "recordId": record.id,
            "name": record.name,
            "relativePath": record.relative_path,
            "format": record.format,
            "size": record.size,
            "sha256": record.sha256,
            "warnings": list(record.warnings),
            "coverage": dict(record.extraction.coverage),
            "adapter": record.extraction.adapter,
            "hitCount": len(hits_payload),
            "acceptedCount": sum(1 for h in hits_payload if h["accepted"]),
            "pendingCount": sum(1 for h in hits_payload if h["status"] == "pending_review"),
            "suggestionCount": sum(1 for h in hits_payload if h["status"] == "suggestion"),
        },
        "units": [
            {"id": unit.id, "kind": unit.kind, "label": unit.label, "text": unit.text}
            for unit in units
        ],
        "hits": hits_payload,
        "entities": [
            entity_payload(project, e)
            for e in project.entities.values()
            if any(h["entityId"] == e.entity_id for h in hits_payload)
        ],
        "revision": project.revision,
    }
