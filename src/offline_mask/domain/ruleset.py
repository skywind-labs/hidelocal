"""离线可携带规则包 v1：导出、校验、差异预览与静态诊断。

规则包只承载用户自建规则（JSON 安全子集）和白名单，不包含可执行脚本、原件、
命中原值、项目映射或模型权重。校验和是去除 ``checksum`` 字段后的规范化 JSON
（UTF-8、键排序、紧凑分隔符）的 SHA-256，用于发现传输损坏或手工误改；它不是
发布者身份签名。
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

from .errors import AppError, ConflictError
from .policy import detect_text
from .rule_dsl import build_rule_scope_map, normalize_rules
from .rules import builtin_rule_catalog


RULESET_FORMAT = "offline-docmask/ruleset/v1"
CREATED_WITH = "offline-docmask/0.2.0"
_RULESET_ID = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
_VERSION = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
_CHECKSUM = re.compile(r"^sha256:[0-9a-f]{64}$")
_TOP_KEYS = {
    "format", "ruleset_id", "version", "display_name", "description",
    "created_with", "rules", "whitelist", "checksum",
}
IMPORT_MODES = ("merge", "replace")


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def rules_config_checksum(rules: dict[str, Any] | None) -> str:
    """当前规范化规则配置的稳定校验和（含自定义规则、白名单、启停与扩展选项）。"""
    normalized = normalize_rules(rules)
    return "sha256:" + sha256_text(canonical_json(normalized))


def _visible_text(value: Any, field: str, *, minimum: int, maximum: int, allow_newlines: bool = False) -> str:
    if not isinstance(value, str):
        raise AppError(f"{field} 需为文本", code="INVALID_RULESET", status_code=422)
    text = value.strip()
    if not minimum <= len(text) <= maximum:
        raise AppError(f"{field} 长度需为 {minimum}–{maximum} 个字符", code="INVALID_RULESET", status_code=422)
    for char in text:
        code = ord(char)
        if code < 32 and not (allow_newlines and char in "\r\n\t"):
            raise AppError(f"{field} 含控制字符", code="INVALID_RULESET", status_code=422)
        if char in "<>〈〉":
            raise AppError(f"{field} 不可含尖括号", code="INVALID_RULESET", status_code=422)
    return text


def normalize_ruleset(raw: Any) -> tuple[dict[str, Any], bool]:
    """校验规则包并返回 (规范化规则包、校验和是否存在且匹配)。

    校验和不匹配会直接拒绝；未提供校验和时允许导入但返回 False，由调用方在
    预览中明确提示。规范化后的规则包总是带重新计算的校验和。
    """
    if not isinstance(raw, dict):
        raise AppError("规则包需为 JSON 对象", code="INVALID_RULESET", status_code=422)
    unknown = sorted(set(raw) - _TOP_KEYS)
    if unknown:
        raise AppError(f"规则包包含未知字段：{'、'.join(unknown[:5])}", code="INVALID_RULESET", status_code=422)
    if raw.get("format") != RULESET_FORMAT:
        raise AppError(f"规则包 format 需为 {RULESET_FORMAT}", code="INVALID_RULESET", status_code=422)
    ruleset_id = raw.get("ruleset_id")
    if not isinstance(ruleset_id, str) or not _RULESET_ID.fullmatch(ruleset_id):
        raise AppError("ruleset_id 需为小写字母开头的 2–64 位小写字母、数字、下划线、点或连字符", code="INVALID_RULESET", status_code=422)
    version = raw.get("version")
    if not isinstance(version, str) or len(version) > 40 or not _VERSION.fullmatch(version):
        raise AppError("version 需为不超过 40 字符的语义化版本号，例如 1.0.0", code="INVALID_RULESET", status_code=422)
    display_name = _visible_text(raw.get("display_name"), "display_name", minimum=1, maximum=80)
    description_raw = raw.get("description", "")
    if not isinstance(description_raw, str) or len(description_raw.strip()) > 500:
        raise AppError("description 最多 500 个字符", code="INVALID_RULESET", status_code=422)
    description = description_raw.strip()
    if any((ord(c) < 32 and c not in "\r\n\t") or c in "<>〈〉" for c in description):
        raise AppError("description 含不受支持的字符", code="INVALID_RULESET", status_code=422)
    created_with = raw.get("created_with", "unknown")
    if not isinstance(created_with, str) or not 1 <= len(created_with.strip()) <= 120 or any(ord(c) < 32 or c in "<>〈〉" for c in created_with.strip()):
        raise AppError("created_with 需为 1–120 个可见字符", code="INVALID_RULESET", status_code=422)
    rules_raw = raw.get("rules")
    whitelist_raw = raw.get("whitelist", [])
    if not isinstance(rules_raw, list):
        raise AppError("规则包 rules 需为列表", code="INVALID_RULESET", status_code=422)
    if not isinstance(whitelist_raw, list):
        raise AppError("规则包 whitelist 需为列表", code="INVALID_RULESET", status_code=422)
    try:
        normalized = normalize_rules({
            "extended": True,
            "stat_ner": False,
            "custom": rules_raw,
            "whitelist": whitelist_raw,
        })
    except AppError as exc:
        raise AppError(f"规则包内容校验失败：{exc.message}", code="INVALID_RULESET", status_code=422) from exc
    body = {
        "format": RULESET_FORMAT,
        "ruleset_id": ruleset_id,
        "version": version,
        "display_name": display_name,
        "description": description,
        "created_with": created_with.strip(),
        "rules": normalized["custom"],
        "whitelist": normalized["whitelist"],
    }
    expected = "sha256:" + sha256_text(canonical_json(body))
    provided = raw.get("checksum")
    verified = False
    if "checksum" in raw:
        if not isinstance(provided, str) or not _CHECKSUM.fullmatch(provided):
            raise AppError("规则包 checksum 需为 sha256:<64 位小写十六进制>", code="INVALID_RULESET_CHECKSUM", status_code=422)
        if provided != expected:
            raise AppError("规则包校验和不匹配：文件内容可能被修改或损坏，已拒绝导入", code="RULESET_CHECKSUM_MISMATCH", status_code=422)
        verified = True
    body["checksum"] = expected
    return body, verified


def build_ruleset(
    project: Any,
    *,
    ruleset_id: str | None = None,
    version: str | None = None,
    display_name: str | None = None,
    description: str = "",
) -> dict[str, Any]:
    normalized = normalize_rules(getattr(project, "rules", None))
    draft = {
        "format": RULESET_FORMAT,
        "ruleset_id": ruleset_id or project.id,
        "version": version or "1.0.0",
        "display_name": display_name or project.name,
        "description": description,
        "created_with": CREATED_WITH,
        "rules": copy.deepcopy(normalized["custom"]),
        "whitelist": copy.deepcopy(normalized["whitelist"]),
    }
    payload, _ = normalize_ruleset(draft)
    return payload


def _rule_signature(rule: dict[str, Any]) -> str:
    semantic = {
        key: rule.get(key) for key in (
            "displayLabel", "pattern", "kind", "priority", "confidence",
            "category", "enabled", "target", "header",
        )
    }
    return canonical_json(semantic)


def _merge_whitelist(existing: list[dict[str, str]], incoming: list[dict[str, str]]) -> list[dict[str, str]]:
    merged = [dict(item) for item in existing]
    seen = {(item["kind"], item["pattern"]) for item in merged}
    for item in incoming:
        marker = (item["kind"], item["pattern"])
        if marker not in seen:
            merged.append(dict(item))
            seen.add(marker)
    return merged


def _candidate_and_changes(
    existing: dict[str, Any], incoming_payload: dict[str, Any], mode: str,
) -> tuple[dict[str, Any], dict[str, list[str]], list[dict[str, Any]]]:
    existing_rules = existing["custom"]
    incoming_rules = incoming_payload["rules"]
    by_label = {rule["label"]: rule for rule in existing_rules}
    added: list[str] = []
    updated: list[str] = []
    unchanged: list[str] = []
    removed: list[str] = []
    conflicts: list[dict[str, Any]] = []
    incoming_labels: set[str] = set()
    for rule in incoming_rules:
        label = rule["label"]
        incoming_labels.add(label)
        previous = by_label.get(label)
        if previous is None:
            added.append(label)
            continue
        if _rule_signature(previous) == _rule_signature(rule):
            unchanged.append(label)
        elif mode == "merge":
            conflicts.append({
                "code": "LABEL_CONFLICT",
                "label": label,
                "existingRuleId": previous.get("id"),
                "incomingRuleId": rule.get("id"),
                "message": f"规则标识 {label} 已存在且定义不同；请更换标识，或改用替换模式整体导入。",
            })
        else:
            updated.append(label)
    if mode == "merge":
        kept = [rule for rule in existing_rules]
        for rule in incoming_rules:
            if rule["label"] not in by_label:
                kept.append(copy.deepcopy(rule))
        candidate = {
            **copy.deepcopy(existing),
            "custom": kept,
            "whitelist": _merge_whitelist(existing["whitelist"], incoming_payload["whitelist"]),
        }
    else:
        removed = [rule["label"] for rule in existing_rules if rule["label"] not in incoming_labels]
        candidate = {
            **copy.deepcopy(existing),
            "custom": copy.deepcopy(incoming_rules),
            "whitelist": copy.deepcopy(incoming_payload["whitelist"]),
        }
    changes = {"added": added, "updated": updated, "unchanged": unchanged, "removed": removed}
    return normalize_rules(candidate), changes, conflicts


def _auto_counts(project: Any, rules: dict[str, Any]) -> tuple[int, list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    total = 0
    for record in project.records.values():
        scoped = build_rule_scope_map(record.extraction.units, rules)
        manual_hits = [hit for hit in record.hits.values() if hit.manual]
        count = 0
        for unit in record.extraction.units:
            manual = [hit for hit in manual_hits if hit.unit_id == unit.id]
            allowed = scoped.get(unit.id, set()) if scoped is not None else None
            for candidate in detect_text(unit.text, unit.id, project.keywords, rules, allowed_rule_ids=allowed):
                if any(candidate.start < hit.end and hit.start < candidate.end for hit in manual):
                    continue
                count += 1
        before = sum(1 for hit in record.hits.values() if not hit.manual)
        rows.append({
            "recordId": record.id, "name": record.name, "relativePath": record.relative_path,
            "before": before, "after": count, "delta": count - before,
        })
        total += count
    return total, rows


def build_import_preview(project: Any, raw: Any, mode: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None, dict[str, Any] | None]:
    """纯计算导入预览；返回 (公开预览、规范化规则包、候选规则配置、导入后元数据)。"""
    if mode not in IMPORT_MODES:
        raise AppError("导入模式仅支持 merge 或 replace", code="INVALID_IMPORT_MODE", status_code=422)
    payload, checksum_verified = normalize_ruleset(raw)
    existing = normalize_rules(getattr(project, "rules", None))
    candidate, changes, conflicts = _candidate_and_changes(existing, payload, mode)
    before_total = sum(1 for record in project.records.values() for hit in record.hits.values() if not hit.manual)
    records: list[dict[str, Any]] = []
    after_total: int | None = None
    if not conflicts:
        after_total, records = _auto_counts(project, candidate)
    enabled_rules = sum(1 for rule in payload["rules"] if rule.get("enabled", True))
    preview = {
        "mode": mode,
        "incoming": {
            "rulesetId": payload["ruleset_id"],
            "version": payload["version"],
            "displayName": payload["display_name"],
            "description": payload["description"],
            "checksum": payload["checksum"],
            "checksumVerified": checksum_verified,
            "ruleCount": len(payload["rules"]),
            "enabledRuleCount": enabled_rules,
            "whitelistCount": len(payload["whitelist"]),
        },
        "changes": changes,
        "conflicts": conflicts,
        "canApply": not conflicts,
        "preview": None if conflicts else {
            "beforeTotal": before_total,
            "afterTotal": after_total,
            "delta": (after_total or 0) - before_total,
            "records": records,
            "note": "仅统计自动识别候选的数量变化；人工补标、接受/拒绝状态与代号映射保持不变，实际保存后以重建结果为准。",
        },
    }
    meta = {
        "id": payload["ruleset_id"],
        "version": payload["version"],
        "displayName": payload["display_name"],
        "checksum": payload["checksum"],
        "checksumVerified": checksum_verified,
        "mode": mode,
        "ruleCount": len(payload["rules"]),
        "appliedChecksum": rules_config_checksum(candidate),
    }
    return preview, payload, candidate if not conflicts else None, meta


def rule_conflicts(rules: dict[str, Any] | None) -> list[dict[str, Any]]:
    """配置级冲突诊断：重复定义与同显示名提示；匹配区间重叠由引擎确定性消解。"""
    normalized = normalize_rules(rules)
    warnings: list[dict[str, Any]] = []
    seen: dict[tuple[str, str], str] = {}
    for rule in normalized["custom"]:
        if not rule.get("enabled", True):
            continue
        signature = (rule["kind"], rule["pattern"] if rule["kind"] == "regex" else rule["pattern"].casefold())
        if signature in seen:
            warnings.append({
                "code": "DUPLICATE_PATTERN", "severity": "warning",
                "message": f"规则 {rule['label']} 与 {seen[signature]} 的匹配内容相同，会产生重复候选。",
                "ruleIds": [seen[signature], rule["label"]],
            })
        else:
            seen[signature] = rule["label"]
    by_display: dict[str, str] = {}
    for rule in normalized["custom"]:
        display = rule["displayLabel"]
        if display in by_display and by_display[display] != rule["label"]:
            warnings.append({
                "code": "SAME_DISPLAY_LABEL", "severity": "info",
                "message": f"规则 {by_display[display]} 与 {rule['label']} 共用显示名“{display}”，请确认审阅时可区分。",
                "ruleIds": [by_display[display], rule["label"]],
            })
        else:
            by_display[display] = rule["label"]
    return warnings


def rules_meta_payload(project: Any) -> dict[str, Any]:
    normalized = normalize_rules(getattr(project, "rules", None))
    checksum = rules_config_checksum(normalized)
    meta = copy.deepcopy(getattr(project, "ruleset_meta", None))
    modified = False
    if isinstance(meta, dict):
        applied = meta.pop("appliedChecksum", None)
        modified = applied != checksum
        meta["modified"] = modified
    else:
        meta = None
    catalog = builtin_rule_catalog(normalized)
    return {
        "version": int(getattr(project, "rule_version", 0)),
        "checksum": checksum,
        "ruleset": meta,
        "conflicts": rule_conflicts(normalized),
        "counts": {
            "builtinTotal": len(catalog),
            "builtinEnabled": sum(1 for item in catalog if item["enabled"]),
            "customTotal": len(normalized["custom"]),
            "customEnabled": sum(1 for item in normalized["custom"] if item.get("enabled", True)),
            "whitelist": len(normalized["whitelist"]),
        },
    }


def rules_audit_payload(project: Any) -> dict[str, Any]:
    """写入导出报告/回执的规则版本快照（不含规则模式正文）。"""
    meta = rules_meta_payload(project)
    normalized = normalize_rules(getattr(project, "rules", None))
    catalog = builtin_rule_catalog(normalized)
    return {
        "version": meta["version"],
        "checksum": meta["checksum"],
        "ruleset": meta["ruleset"],
        "builtinEnabled": [item["id"] for item in catalog if item["enabled"]],
        "builtinDisabled": list(normalized["disabled_builtin"]),
        "customEnabledCount": sum(1 for rule in normalized["custom"] if rule.get("enabled", True)),
        "customDisabledCount": sum(1 for rule in normalized["custom"] if not rule.get("enabled", True)),
        "whitelistCount": len(normalized["whitelist"]),
    }


def rule_history_payload(project: Any) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for entry in reversed(getattr(project, "rule_history", []) or []):
        rules = normalize_rules(entry.get("rules"))
        ruleset = entry.get("ruleset")
        ruleset_summary = None
        if isinstance(ruleset, dict):
            ruleset_summary = {
                "id": ruleset.get("id"), "version": ruleset.get("version"),
                "checksum": ruleset.get("checksum"),
            }
        items.append({
            "version": int(entry.get("version", 0)),
            "createdAt": entry.get("createdAt"),
            "reason": entry.get("reason", ""),
            "checksum": entry.get("checksum", ""),
            "customCount": len(rules["custom"]),
            "enabledCustomCount": sum(1 for rule in rules["custom"] if rule.get("enabled", True)),
            "disabledBuiltinCount": len(rules["disabled_builtin"]),
            "whitelistCount": len(rules["whitelist"]),
            "ruleset": ruleset_summary,
            "current": int(entry.get("version", 0)) == int(getattr(project, "rule_version", 0)),
        })
    return {"currentVersion": int(getattr(project, "rule_version", 0)), "items": items}
