"""v2 review planning: one server-owned source of truth for categories, coverage and gates.

The plan is computed from the vault each time it is requested.  It never returns
the contents of an unselected value and never changes review decisions.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from ..domain.categories import category_catalog, category_for, review_level
from ..domain.contracts import Project, Record


# Content that is *removed with its carrier* is safe to describe as a format
# boundary.  These messages, in contrast, mean that recognisable content may
# remain unexamined, so the file cannot be called fully checked.
_UNCHECKED_HINTS = (
    "未纳入 OCR", "未进行 OCR", "未 OCR", "未识别", "OCR 失败", "OCR 未识别",
    "无法解码", "可能未被识别", "未检查", "超过 OCR 上限", "无法检查",
)


def coverage_for_record(record: Record) -> dict[str, Any]:
    warnings = list(dict.fromkeys([*record.warnings, *record.extraction.warnings]))
    issues = [w for w in warnings if any(hint in w for hint in _UNCHECKED_HINTS)]
    format_notes = [w for w in warnings if w not in issues]
    units_with_text = sum(1 for unit in record.extraction.units if unit.text.strip())
    # An image/PDF with no readable text and a warning about unrecognised OCR
    # is already an issue above.  A genuinely empty native document remains a
    # complete (though warning-bearing) check.
    status = "partial" if issues else "complete"
    return {
        "status": status,
        "issues": issues,
        "formatNotes": format_notes,
        "units": len(record.extraction.units),
        "unitsWithText": units_with_text,
        "adapter": record.extraction.adapter,
        "structured": dict(record.extraction.coverage),
    }


def build_review_plan(project: Project) -> dict[str, Any]:
    selected = list(project.category_selection)
    selected_set = set(selected)
    catalog = {item["id"]: item for item in category_catalog()}
    counts: dict[str, Counter] = {key: Counter() for key in catalog}
    records: list[dict[str, Any]] = []

    for record in project.records.values():
        coverage = coverage_for_record(record)
        per_category: dict[str, Counter] = {key: Counter() for key in catalog}
        accepted = pending = suggestions = retained = 0
        for hit in record.hits.values():
            category = category_for(hit.label, hit.source)
            if category not in catalog:
                category = "other"
            level = review_level(hit)
            bucket = per_category[category]
            bucket["total"] += 1
            counts[category]["total"] += 1
            if hit.status == "accepted":
                bucket["accepted"] += 1
                counts[category]["accepted"] += 1
                if category in selected_set:
                    bucket["effective"] += 1
                    counts[category]["effective"] += 1
                    accepted += 1
                else:
                    bucket["disabled"] += 1
                    counts[category]["disabled"] += 1
            elif hit.status == "pending_review":
                pending += 1
                bucket["pending"] += 1
                counts[category]["pending"] += 1
                if category in selected_set:
                    bucket["pendingIncluded"] += 1
                    counts[category]["pendingIncluded"] += 1
            elif hit.status == "suggestion":
                suggestions += 1
                bucket["suggestion"] += 1
                counts[category]["suggestion"] += 1
            else:
                retained += 1
                bucket["rejected"] += 1
                counts[category]["rejected"] += 1
        pending_included = sum(per_category[key]["pendingIncluded"] for key in catalog)
        record_summary = next((r for r in project.records.values() if r.id == record.id), record)
        records.append(
            {
                "recordId": record.id,
                "name": record.name,
                "relativePath": record.relative_path,
                "format": record.format,
                "size": record.size,
                "revision": project.revision,
                "hits": len(record.hits),
                "accepted": accepted,
                "pending": pending,
                "pendingIncluded": pending_included,
                "suggestions": suggestions,
                "retained": retained,
                "manual": sum(1 for hit in record.hits.values() if hit.manual),
                "coverage": coverage,
                "reviewState": "pending" if pending_included else coverage["status"],
                "categories": {
                    key: {k: per_category[key][k] for k in ("total", "accepted", "effective", "disabled", "pending", "pendingIncluded", "suggestion", "rejected")}
                    for key in catalog if per_category[key]["total"] > 0
                },
                "warnings": list(record.warnings),
            }
        )

    categories = []
    for order, key in enumerate(catalog):
        item = catalog[key]
        c = counts[key]
        categories.append(
            {
                **item,
                "selected": key in selected_set,
                "counts": {k: c[k] for k in ("total", "accepted", "effective", "disabled", "pending", "pendingIncluded", "suggestion", "rejected")},
            }
        )
    categories.sort(key=lambda item: (-item["counts"]["total"], item["order"]))

    blockers: list[dict[str, Any]] = []
    pending_total = sum(c["pendingIncluded"] for c in counts.values())
    if pending_total:
        blockers.append(
            {
                "code": "PENDING_REVIEW",
                "severity": "blocking",
                "title": f"仍有 {pending_total} 处待确认",
                "detail": "中置信度命中需要逐项接受或排除；类别开关不会自动确认结果。",
                "count": pending_total,
            }
        )
    for rec in records:
        if rec["coverage"]["status"] != "complete":
            blockers.append(
                {
                    "code": "UNCHECKED_REGIONS",
                    "severity": "blocking",
                    "recordId": rec["recordId"],
                    "title": f"{rec['name']} 部分未检查",
                    "detail": "；".join(rec["coverage"]["issues"][:3]) or "存在未能确认的识别区域。",
                    "count": len(rec["coverage"]["issues"]),
                }
            )
    warnings = [
        {
            "code": "FORMAT_BOUNDARY",
            "severity": "warning",
            "recordId": rec["recordId"],
            "title": f"{rec['name']} 有格式边界提示",
            "detail": "；".join(rec["coverage"]["formatNotes"][:3]),
            "count": len(rec["coverage"]["formatNotes"]),
        }
        for rec in records if rec["coverage"]["formatNotes"]
    ]
    accepted_total = sum(c["effective"] for c in counts.values())
    suggestions_total = sum(c["suggestion"] for c in counts.values())
    if not records:
        status = "empty"
    elif blockers:
        status = "blocked"
    elif accepted_total:
        status = "ready"
    else:
        status = "nothing"
    return {
        "schema": "offline-docmask/review-plan/2",
        "projectId": project.id,
        "projectName": project.name,
        "revision": project.revision,
        "generatedFrom": "server",
        "categories": categories,
        "categorySelection": selected,
        "records": records,
        "summary": {
            "files": len(records),
            "hits": sum(c["total"] for c in counts.values()),
            "accepted": accepted_total,
            "pending": pending_total,
            "suggestions": suggestions_total,
            "disabled": sum(c["disabled"] for c in counts.values()),
            "rejected": sum(c["rejected"] for c in counts.values()),
            "selectedCategories": len(selected),
            "totalCategories": len(catalog),
            "recordCoverage": dict(Counter(rec["coverage"]["status"] for rec in records)),
            "canExport": status in {"ready", "nothing"},
            "status": status,
            "blockers": blockers,
            "warnings": warnings,
        },
    }
