from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from offline_mask.cli import main
from offline_mask.domain.errors import AppError, ConflictError
from offline_mask.domain.policy import detect_text
from offline_mask.domain.rule_dsl import normalize_rules
from offline_mask.domain.rules import BUILTIN_RULES, EXTENDED_BUILTIN_RULES, RULE_CATEGORIES, builtin_rule_catalog
from offline_mask.domain.ruleset import (
    RULESET_FORMAT,
    build_ruleset,
    canonical_json,
    normalize_ruleset,
    rule_history_payload,
    rules_audit_payload,
    rules_config_checksum,
    rules_meta_payload,
    sha256_text,
)
from offline_mask.vault.store import VaultStore
from offline_mask.web.app import create_app


TOKEN = "ruleset-management-test-token"
TEXT = "项目编号 PRJ-2026，客户手机 13800138000，合同 HT-2025。"
PROJECT_CODE = {
    "label": "project_code",
    "displayLabel": "项目编号",
    "kind": "regex",
    "pattern": r"PRJ-\d{4}",
    "category": "project_info",
    "priority": 110,
    "confidence": 0.95,
}
CONTRACT_NO = {
    "label": "contract_no",
    "displayLabel": "合同编号",
    "kind": "regex",
    "pattern": r"HT-\d{4}",
    "category": "financial_info",
    "priority": 115,
    "confidence": 0.92,
}


def _project_with_text(tmp_path: Path):
    data = tmp_path / "data"
    store = VaultStore(data)
    project = store.create_project("虚构审计项目")
    source = tmp_path / "memo.txt"
    source.write_text(TEXT, encoding="utf-8")
    store.add_record(project.id, temp_path=source, original_name="memo.txt", fmt="txt")
    return store, data, store.get(project.id)


def _hits(project) -> list:
    return [hit for record in project.records.values() for hit in record.hits.values()]


def _rule_incoming(payload: dict, new_rule: dict, *, version: str = "1.1.0") -> dict:
    raw = copy.deepcopy(payload)
    raw.pop("checksum", None)
    raw["version"] = version
    raw["rules"].append(copy.deepcopy(new_rule))
    return raw


def test_normalize_rules_catalog_defaults_and_validation():
    rows = [(rule.id, rule.label, rule.priority) for rule in BUILTIN_RULES + EXTENDED_BUILTIN_RULES]
    assert len(rows) == 14
    assert len({rule_id for rule_id, _, _ in rows}) == 14
    assert {rule.label for rule in BUILTIN_RULES} == {"phone", "amount", "id_card", "email", "bank_card"}
    assert {rule.label for rule in EXTENDED_BUILTIN_RULES} == {
        "landline", "passport", "license_plate", "vin", "ipv4", "mac", "credit_code", "url", "ipv6",
    }
    assert set(RULE_CATEGORIES) == {
        "general", "personal_info", "financial_info", "technical_info",
        "project_info", "organization_info", "vehicle_info",
    }
    assert RULE_CATEGORIES["technical_info"] == "IT 审计"
    assert RULE_CATEGORIES["financial_info"] == "财务审计"

    raw_rule = {
        "label": "project_code",
        "displayLabel": "项目编号",
        "kind": "regex",
        "pattern": r"PRJ-\d{4}",
        "category": "project_info",
    }
    legacy = normalize_rules({"custom": [raw_rule]})
    assert legacy["disabled_builtin"] == []
    assert legacy["extended"] is False and legacy["stat_ner"] is False
    rule = legacy["custom"][0]
    assert rule["id"].startswith("custom:") and len(rule["id"]) == len("custom:") + 12
    assert rule["category"] == "project_info"
    assert rule["enabled"] is True
    assert rule["target"] == "all" and rule["header"] is None

    catalog = builtin_rule_catalog(legacy)
    assert len(catalog) == 14
    assert sum(item["enabled"] for item in catalog) == 5
    assert {item["category"] for item in catalog} <= set(RULE_CATEGORIES)
    assert all(item["description"] and item["sample"] for item in catalog)

    extended = normalize_rules({
        "extended": True,
        "disabled_builtin": ["builtin:cn_mobile", "builtin:cn_mobile"],
    })
    assert extended["disabled_builtin"] == ["builtin:cn_mobile"]
    catalog_extended = builtin_rule_catalog(extended)
    enabled_ids = {item["id"] for item in catalog_extended if item["enabled"]}
    assert len(enabled_ids) == 13
    assert "builtin:cn_mobile" not in enabled_ids and "builtin:ipv4" in enabled_ids

    for patch in (
        {"disabled_builtin": ["builtin:not_real"]},
        {"disabled_builtin": "builtin:cn_mobile"},
        {"stat_ner": "yes"},
        {"custom": [dict(raw_rule, category="vehicle_info")]},
        {"custom": [dict(raw_rule, category="not_a_category")]},
        {"custom": [dict(raw_rule, enabled="yes")]},
        {"custom": [dict(raw_rule, id="custom:000000000000")]},
        {"custom": [dict(raw_rule, priority=151)]},
        {"custom": [dict(raw_rule, confidence=0.4)]},
        {"custom": [dict(raw_rule, label="PRJ 编号")]},
        {"custom": [dict(raw_rule, label="other", displayLabel="另一个", id=rule["id"])]},
        {"custom": [dict(raw_rule), dict(raw_rule, displayLabel="重复标签", id=None)]},
        {"custom": [dict(raw_rule, pattern="(a+)+")]},
        {"whitelist": [{"kind": "lookup", "pattern": "x"}]},
    ):
        with pytest.raises(AppError) as excinfo:
            normalize_rules(patch)
        assert excinfo.value.status_code in {409, 422}

    too_many = [
        {"label": f"r{index}", "displayLabel": "批量规则", "pattern": rf"X-{index:03d}"}
        for index in range(101)
    ]
    with pytest.raises(AppError) as excinfo:
        normalize_rules({"custom": too_many})
    assert excinfo.value.code == "INVALID_RULE"


def test_detect_text_respects_builtin_extends_disabled_and_priority():
    text = "项目编号 PRJ-2026-001，手机号 13800138000。"
    default_hits = detect_text(text, "u1", [], normalize_rules({}))
    assert {hit.label for hit in default_hits} == {"phone"}
    assert detect_text("IP 192.0.2.10", "u1", [], normalize_rules({})) == []
    assert {hit.label for hit in detect_text("IP 192.0.2.10", "u1", [], normalize_rules({"extended": True}))} == {"ipv4"}
    assert detect_text("IP 192.0.2.10", "u1", [], normalize_rules({"extended": True, "disabled_builtin": ["builtin:ipv4"]})) == []
    assert detect_text("IP 192.0.2.10", "u1", [], normalize_rules({"disabled_builtin": ["builtin:ipv4"]})) == []

    rules = normalize_rules({
        "custom": [
            {
                "label": "project_low",
                "displayLabel": "低优先编号",
                "kind": "regex",
                "pattern": r"PRJ-2026-00[0-9]",
                "category": "project_info",
                "priority": 50,
                "confidence": 0.9,
            },
            {
                "label": "project_high",
                "displayLabel": "高优先编号",
                "kind": "regex",
                "pattern": r"PRJ-2026-001",
                "category": "project_info",
                "priority": 120,
                "confidence": 0.9,
            },
            {
                "label": "phone_custom_lower",
                "displayLabel": "自定义号码",
                "kind": "regex",
                "pattern": r"13800138000",
                "category": "general",
                "priority": 150,
                "confidence": 1.0,
            },
        ]
    })
    hits = detect_text(text, "u1", ["13800138000"], rules)
    assert [hit.label for hit in hits] == ["project_high", "phone"]
    assert all(hit.rule_id != "custom:unused" for hit in hits)

    disabled = normalize_rules({
        "custom": [
            {"label": "project_off", "displayLabel": "停用编号", "pattern": r"PRJ-\d{4}", "category": "project_info", "enabled": False},
        ]
    })
    assert detect_text("PRJ-2026", "u1", [], disabled) == []

    # Existing callers can still pass the legacy rules dictionary directly.
    old_style = {"extended": False, "stat_ner": False, "custom": [], "whitelist": []}
    assert {hit.label for hit in detect_text("电话 13800138000", "u1", [], old_style)} == {"phone"}


def test_ruleset_normalize_checksum_and_tamper_rejection():
    project = SimpleNamespace(id="prj_demo", name="虚构项目", rules=normalize_rules({"custom": [PROJECT_CODE]}))
    payload = build_ruleset(project, ruleset_id="audit_basic", version="1.2.0", display_name="审计基础规则", description="全部为合成数据")
    assert payload["format"] == RULESET_FORMAT
    assert payload["ruleset_id"] == "audit_basic" and payload["version"] == "1.2.0"
    assert payload["rules"][0]["label"] == "project_code"
    assert payload["rules"][0]["category"] == "project_info"
    body = {key: value for key, value in payload.items() if key != "checksum"}
    assert payload["checksum"] == "sha256:" + sha256_text(canonical_json(body))
    assert json.loads(canonical_json(body)) == body
    normalized, verified = normalize_ruleset(payload)
    assert verified is True and normalized == payload

    without_checksum = copy.deepcopy(payload)
    without_checksum.pop("checksum")
    normalized, verified = normalize_ruleset(without_checksum)
    assert verified is False and normalized["checksum"] == payload["checksum"]

    for checksum in ("", "sha256:bad", "md5:1234", None, 42):
        bad = copy.deepcopy(payload)
        bad["checksum"] = checksum
        with pytest.raises(AppError) as excinfo:
            normalize_ruleset(bad)
        assert excinfo.value.code == "INVALID_RULESET_CHECKSUM"

    tampered = copy.deepcopy(payload)
    tampered["description"] = "被修改"
    with pytest.raises(AppError) as excinfo:
        normalize_ruleset(tampered)
    assert excinfo.value.code == "RULESET_CHECKSUM_MISMATCH" and excinfo.value.status_code == 422

    malicious = copy.deepcopy(payload)
    malicious.pop("checksum")
    malicious["rules"][0]["pattern"] = "(a+)+"
    with pytest.raises(AppError):
        normalize_ruleset(malicious)

    for key, value in (
        ("format", "offline-docmask/ruleset/v999"),
        ("ruleset_id", "Bad ID"),
        ("version", "v1.0"),
        ("display_name", ""),
        ("description", "x" * 501),
        ("rules", "not-a-list"),
    ):
        bad = copy.deepcopy(without_checksum)
        bad[key] = value
        with pytest.raises(AppError):
            normalize_ruleset(bad)
    for extra in ({"projectId": "prj_x"}, {"entities": []}):
        bad = copy.deepcopy(without_checksum)
        bad.update(extra)
        with pytest.raises(AppError):
            normalize_ruleset(bad)


def test_store_export_preview_import_merge_modified_rollback_and_persistence(tmp_path, monkeypatch):
    store, data, project = _project_with_text(tmp_path)
    pid = project.id
    store.set_rules(pid, {"custom": [PROJECT_CODE]})
    project = store.get(pid)
    assert project.rule_version == 1
    assert {(hit.label, hit.value) for hit in _hits(project)} == {("project_code", "PRJ-2026"), ("phone", "13800138000")}
    assert rules_meta_payload(project)["ruleset"] is None
    assert rules_meta_payload(project)["counts"] == {
        "builtinTotal": 14, "builtinEnabled": 5, "customTotal": 1, "customEnabled": 1, "whitelist": 0,
    }

    payload = store.export_ruleset(
        pid, ruleset_id="audit_basic", version="1.0.0", display_name="审计基础规则", description="合成规则",
    )
    dumped = json.dumps(payload, ensure_ascii=False)
    assert "13800138000" not in dumped and "PRJ-2026，" not in dumped
    assert set(payload) == {"format", "ruleset_id", "version", "display_name", "description", "created_with", "rules", "whitelist", "checksum"}

    incoming_raw = _rule_incoming(payload, CONTRACT_NO)
    preview = store.preview_ruleset_import(pid, incoming_raw, "merge")
    assert preview["canApply"] is True and preview["conflicts"] == []
    assert preview["incoming"]["checksumVerified"] is False
    assert preview["incoming"]["version"] == "1.1.0"
    assert preview["changes"] == {
        "added": ["contract_no"], "updated": [], "unchanged": ["project_code"], "removed": [],
    }
    assert preview["preview"]["beforeTotal"] == 2 and preview["preview"]["afterTotal"] == 3
    assert preview["preview"]["delta"] == 1
    assert store.get(pid).rule_version == 1 and len(_hits(store.get(pid))) == 2

    incoming, verified = normalize_ruleset(incoming_raw)
    assert verified is False
    with pytest.raises(ConflictError) as excinfo:
        store.import_ruleset(
            pid, incoming_raw, mode="merge", expected_checksum="sha256:" + "0" * 64, expected_version="1.1.0",
        )
    assert excinfo.value.code == "RULESET_PREVIEW_STALE" and excinfo.value.status_code == 409
    with pytest.raises(ConflictError) as excinfo:
        store.import_ruleset(
            pid, incoming_raw, mode="merge", expected_checksum=incoming["checksum"], expected_version="9.9.9",
        )
    assert excinfo.value.code == "RULESET_PREVIEW_STALE"
    assert store.get(pid).rule_version == 1

    applied = store.import_ruleset(pid, incoming_raw, mode="merge", expected_checksum=incoming["checksum"], expected_version="1.1.0")
    applied_rules = copy.deepcopy(applied.rules)
    assert applied.rule_version == 2 and len(applied.rule_history) == 2
    assert {(hit.label, hit.value) for hit in _hits(applied)} == {
        ("project_code", "PRJ-2026"), ("contract_no", "HT-2025"), ("phone", "13800138000"),
    }
    meta = rules_meta_payload(applied)
    assert meta["version"] == 2 and meta["ruleset"]["id"] == "audit_basic"
    assert meta["ruleset"]["version"] == "1.1.0" and meta["ruleset"]["checksumVerified"] is False
    assert meta["ruleset"]["mode"] == "merge" and meta["ruleset"]["modified"] is False
    assert meta["ruleset"]["ruleCount"] == 2
    assert meta["counts"]["customTotal"] == 2 and meta["counts"]["customEnabled"] == 2
    assert rules_audit_payload(applied) == {
        "version": 2,
        "checksum": rules_config_checksum(applied.rules),
        "ruleset": meta["ruleset"],
            "builtinEnabled": [rule.id for rule in BUILTIN_RULES],
        "builtinDisabled": [],
        "customEnabledCount": 2,
        "customDisabledCount": 0,
        "whitelistCount": 0,
    }
    assert [item["version"] for item in rule_history_payload(applied)["items"]] == [2, 1]
    assert [item["current"] for item in rule_history_payload(applied)["items"]] == [True, False]

    # Re-importing with a verified checksum records another auditable version (the verification mark changes).
    store.import_ruleset(pid, incoming, mode="merge", expected_checksum=incoming["checksum"], expected_version="1.1.0")
    assert store.get(pid).rule_version == 3
    assert [item["version"] for item in rule_history_payload(store.get(pid))["items"]] == [3, 2, 1]

    export = store.export(pid)
    assert export["report"]["rules"]["version"] == 3
    assert export["report"]["rules"]["customEnabledCount"] == 2
    assert export["report"]["rules"]["ruleset"]["checksum"] == meta["ruleset"]["checksum"]
    manifest = json.loads(Path(export["manifestPath"]).read_text(encoding="utf-8"))
    assert manifest["rules"]["version"] == 3
    assert manifest["rules"]["checksum"] == export["report"]["rules"]["checksum"]
    assert manifest["rules"]["ruleset"]["id"] == "audit_basic"
    report_text = Path(export["mappingPath"]).parent.joinpath("report.json").read_text(encoding="utf-8")
    assert r"PRJ-\d{4}" not in report_text and "13800138000" not in report_text
    redacted = Path(export["redactedDirectory"]).joinpath(export["files"][0]["relativePath"]).read_text(encoding="utf-8")
    assert "13800138000" not in redacted and "PRJ-2026" not in redacted and "HT-2025" not in redacted

    # Review state survives automatic re-evaluation after an explicit rule edit.
    phone_before = next(hit for hit in _hits(applied) if hit.label == "phone")
    store.set_hit_status(pid, phone_before.id, False)
    store.update_hit_mode(pid, phone_before.id, "blank")
    edited_rules = copy.deepcopy(applied_rules)
    edited_rules["custom"][0]["priority"] = 118
    store.set_rules(pid, edited_rules)
    modified = store.get(pid)
    assert modified.rule_version == 4
    modified_meta = rules_meta_payload(modified)
    assert modified_meta["ruleset"]["id"] == "audit_basic"
    assert modified_meta["ruleset"]["mode"] == "merge" and modified_meta["ruleset"]["modified"] is True
    phone_after = next(hit for hit in _hits(modified) if hit.label == "phone")
    assert phone_after.status == "rejected" and phone_after.mode == "blank"

    rolled = store.rollback_rules(pid, 2)
    assert rolled.rule_version == 5
    assert rolled.rules == normalize_rules(applied_rules)
    rolled_meta = rules_meta_payload(rolled)
    assert rolled_meta["ruleset"]["modified"] is False and rolled_meta["ruleset"]["id"] == "audit_basic"
    assert [item["version"] for item in rule_history_payload(rolled)["items"]] == [5, 4, 3, 2, 1]
    assert "v2" in next(item["reason"] for item in rolled.rule_history if item["version"] == 5)

    # Rolling back to the current version is a checked no-op.
    assert store.rollback_rules(pid, 5).rule_version == 5
    with pytest.raises(AppError) as excinfo:
        store.rollback_rules(pid, 999)
    assert excinfo.value.code == "NOT_FOUND" and excinfo.value.status_code == 404
    for invalid in (0, -1, True, "2"):
        with pytest.raises(AppError) as excinfo:
            store.rollback_rules(pid, invalid)  # type: ignore[arg-type]
        assert excinfo.value.code == "INVALID_RULE_VERSION" and excinfo.value.status_code == 422

    raw_audit = (data / "audit.jsonl").read_text(encoding="utf-8")
    actions = [json.loads(line)["action"] for line in raw_audit.splitlines() if line.strip()]
    for action in ("ruleset.exported", "rules.updated", "ruleset.imported", "rules.rolled_back"):
        assert action in actions
    assert "13800138000" not in raw_audit and "PRJ-2026" not in raw_audit and "HT-2025" not in raw_audit
    assert r"PRJ-\d{4}" not in raw_audit and r"HT-\d{4}" not in raw_audit

    saved = store.get(pid)
    store.close()
    reopened = VaultStore(data)
    try:
        loaded = reopened.get(pid)
        assert loaded.rules == saved.rules
        assert loaded.rule_version == 5 and len(loaded.rule_history) == 5
        assert loaded.ruleset_meta == saved.ruleset_meta
        assert rules_meta_payload(loaded)["version"] == 5
    finally:
        reopened.close()


def test_store_import_replace_conflicts_and_whitelist(tmp_path):
    store, data, project = _project_with_text(tmp_path)
    pid = project.id
    try:
        store.set_rules(pid, {"custom": [PROJECT_CODE], "whitelist": [{"kind": "literal", "pattern": "原白名单"}]})
        payload = store.export_ruleset(pid, ruleset_id="audit_basic", version="1.0.0")

        conflict_raw = copy.deepcopy(payload)
        conflict_raw.pop("checksum")
        conflict_raw["version"] = "1.1.0"
        conflict_raw["rules"][0]["pattern"] = r"PRJ-\d{5}"
        conflict_raw["rules"][0].pop("id", None)
        conflict_raw["whitelist"] = []
        preview = store.preview_ruleset_import(pid, conflict_raw, "merge")
        assert preview["canApply"] is False and preview["preview"] is None
        assert preview["changes"]["updated"] == [] and preview["changes"]["unchanged"] == []
        assert preview["conflicts"][0]["code"] == "LABEL_CONFLICT"
        with pytest.raises(ConflictError) as excinfo:
            store.import_ruleset(pid, conflict_raw, mode="merge", expected_version="1.1.0")
        assert excinfo.value.code == "RULESET_CONFLICT" and excinfo.value.status_code == 409
        assert store.get(pid).rule_version == 1

        replace_preview = store.preview_ruleset_import(pid, conflict_raw, "replace")
        assert replace_preview["canApply"] is True and replace_preview["conflicts"] == []
        assert replace_preview["changes"] == {"added": [], "updated": ["project_code"], "unchanged": [], "removed": []}
        assert replace_preview["preview"]["afterTotal"] == 1 and replace_preview["preview"]["delta"] == -1
        incoming, verified = normalize_ruleset(conflict_raw)
        assert verified is False
        replaced = store.import_ruleset(
            pid, conflict_raw, mode="replace",
            expected_checksum=incoming["checksum"], expected_version=incoming["version"],
        )
        assert replaced.rule_version == 2
        assert replaced.rules["whitelist"] == []  # replace swaps the package whitelist
        assert replaced.rules["custom"][0]["pattern"] == r"PRJ-\d{5}"
        assert {hit.label for hit in _hits(replaced)} == {"phone"}
        assert rules_meta_payload(replaced)["ruleset"]["mode"] == "replace"
        assert rules_meta_payload(replaced)["ruleset"]["checksumVerified"] is False

        # Merge keeps existing whitelist entries and appends new ones without duplicates.
        merged_raw = copy.deepcopy(conflict_raw)
        merged_raw["version"] = "1.2.0"
        merged_raw["rules"].append(copy.deepcopy(CONTRACT_NO))
        merged_raw["whitelist"] = [{"kind": "literal", "pattern": "新白名单"}, {"kind": "literal", "pattern": "新白名单"}]
        merged = store.import_ruleset(pid, merged_raw, mode="merge")
        assert merged.rule_version == 3
        by_label = {item["label"]: item for item in merged.rules["custom"]}
        assert set(by_label) == {"project_code", "contract_no"}
        assert by_label["project_code"]["pattern"] == r"PRJ-\d{5}"
        assert [item["pattern"] for item in merged.rules["whitelist"]] == ["新白名单"]
        assert merged.ruleset_meta["mode"] == "merge"

        tampered = copy.deepcopy(payload)
        tampered["rules"][0]["priority"] = 111
        with pytest.raises(AppError) as excinfo:
            store.preview_ruleset_import(pid, tampered, "merge")
        assert excinfo.value.code == "RULESET_CHECKSUM_MISMATCH"
        with pytest.raises(AppError) as excinfo:
            store.preview_ruleset_import(pid, payload, "overwrite")
        assert excinfo.value.code == "INVALID_IMPORT_MODE"
    finally:
        store.close()


def _api_project(tmp_path: Path):
    data = tmp_path / "api-data"
    store = VaultStore(data)
    project = store.create_project("虚构接口项目")
    source = tmp_path / "api-memo.txt"
    source.write_text(TEXT, encoding="utf-8")
    store.add_record(project.id, temp_path=source, original_name="api-memo.txt", fmt="txt")
    store.set_rules(project.id, {"custom": [PROJECT_CODE]})
    store.close()
    app = create_app(data, session_token=TOKEN, allowed_hosts={"testserver"})
    return TestClient(app), data, project.id


def _api_hits(client: TestClient, base: str, payload: dict) -> list[dict]:
    return [
        hit
        for record in payload["records"]
        for hit in client.get(f"{base}/records/{record['recordId']}").json()["hits"]
    ]


def test_http_api_ruleset_lifecycle_and_error_codes(tmp_path):
    client, _data, pid = _api_project(tmp_path)
    base = f"/api/projects/{pid}"
    with client:
        assert client.get(f"{base}/rules/history").status_code == 401
        assert client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
        assert client.get(f"{base}/rules/history").status_code == 200

        initial = client.get(base).json()
        assert initial["rulesMeta"]["version"] == 1
        assert initial["rulesMeta"]["counts"]["builtinEnabled"] == 5
        assert initial["rulesMeta"]["counts"]["customEnabled"] == 1
        assert initial["rulesMeta"]["ruleset"] is None
        assert len(initial["ruleCatalog"]) == 14
        assert {item["id"] for item in initial["ruleCatalog"] if item["enabled"]} == {
            "builtin:cn_mobile", "builtin:cn_id_card", "builtin:email", "builtin:bank_card", "builtin:amount",
        }

        exported = client.post(
            f"{base}/rules/export",
            json={"ruleset_id": "audit_basic", "version": "1.0.0", "display_name": "审计基础", "description": "接口测试合成规则"},
        )
        assert exported.status_code == 200
        payload = exported.json()
        assert payload["format"] == RULESET_FORMAT and payload["ruleset_id"] == "audit_basic"
        assert "13800138000" not in exported.text and "PRJ-2026，" not in exported.text

        bad_origin = client.post(f"{base}/rules/import-preview", json={"raw": payload, "mode": "merge"}, headers={"origin": "http://evil.example"})
        assert bad_origin.status_code == 403 and bad_origin.json()["error"]["code"] == "INVALID_ORIGIN"

        preview_resp = client.post(f"{base}/rules/import-preview", json={"raw": payload, "mode": "merge"})
        assert preview_resp.status_code == 200
        preview = preview_resp.json()
        assert preview["canApply"] is True and preview["incoming"]["checksumVerified"] is True
        assert preview["preview"]["delta"] == 0

        imported = client.post(
            f"{base}/rules/import",
            json={
                "raw": payload, "mode": "merge", "expected_checksum": payload["checksum"], "expected_version": "1.0.0",
            },
        )
        assert imported.status_code == 200
        imported_body = imported.json()
        assert imported_body["project"]["rulesMeta"]["version"] == 2
        assert imported_body["project"]["rulesMeta"]["ruleset"]["id"] == "audit_basic"
        assert imported_body["project"]["rulesMeta"]["ruleset"]["modified"] is False
        assert imported_body["rulesMeta"]["version"] == 2
        assert [item["version"] for item in imported_body["history"]["items"]] == [2, 1]

        history = client.get(f"{base}/rules/history").json()
        assert history["currentVersion"] == 2
        assert history["items"][0]["current"] is True and history["items"][1]["current"] is False
        assert all("13800138000" not in json.dumps(item, ensure_ascii=False) for item in history["items"])

        edit = client.put(f"{base}/rules", json={"extended": False, "disabled_builtin": ["builtin:cn_mobile"], "custom": payload["rules"], "whitelist": []})
        assert edit.status_code == 200
        edited = edit.json()
        assert edited["rulesMeta"]["version"] == 3
        assert edited["rules"]["disabled_builtin"] == ["builtin:cn_mobile"]
        assert edited["rulesMeta"]["ruleset"]["id"] == "audit_basic" and edited["rulesMeta"]["ruleset"]["modified"] is True
        assert edited["rulesMeta"]["counts"]["builtinEnabled"] == 4
        assert edited["stats"]["hits"] == 1
        assert {hit["label"] for hit in _api_hits(client, base, edited)} == {"project_code"}

        rolled = client.post(f"{base}/rules/rollback", json={"target_version": 2})
        assert rolled.status_code == 200
        rolled_project = rolled.json()["project"]
        assert rolled_project["rulesMeta"]["version"] == 4
        assert rolled_project["rules"]["disabled_builtin"] == []
        assert rolled_project["rulesMeta"]["ruleset"]["modified"] is False
        assert rolled_project["stats"]["hits"] == 2
        assert [item["version"] for item in rolled.json()["history"]["items"]] == [4, 3, 2, 1]
        assert rolled.json()["history"]["items"][0]["current"] is True

        missing = client.post(f"{base}/rules/rollback", json={"target_version": 999})
        assert missing.status_code == 404 and missing.json()["error"]["code"] == "NOT_FOUND"
        invalid = client.post(f"{base}/rules/rollback", json={"target_version": 0})
        assert invalid.status_code == 422

        # Stale expected metadata is refused without changing the project version.
        stale = client.post(
            f"{base}/rules/import",
            json={"raw": payload, "mode": "merge", "expected_checksum": "sha256:" + "f" * 64, "expected_version": "1.0.0"},
        )
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "RULESET_PREVIEW_STALE"
        assert client.get(base).json()["rulesMeta"]["version"] == 4

        # A modified package explicitly replacing v1.0.0 changes the project code rule.
        incoming_raw = _rule_incoming(payload, CONTRACT_NO)
        incoming_raw["rules"][0]["pattern"] = r"PRJ-\d{5}"
        incoming_raw["rules"][0].pop("id", None)
        preview_replace = client.post(f"{base}/rules/import-preview", json={"raw": incoming_raw, "mode": "replace"}).json()
        assert preview_replace["canApply"] is True and preview_replace["incoming"]["checksumVerified"] is False
        assert preview_replace["changes"]["updated"] == ["project_code"]
        assert preview_replace["preview"]["afterTotal"] == 2 and preview_replace["preview"]["beforeTotal"] == 2
        assert preview_replace["preview"]["delta"] == 0
        replaced = client.post(
            f"{base}/rules/import",
            json={
                "raw": incoming_raw, "mode": "replace",
                "expected_checksum": preview_replace["incoming"]["checksum"],
                "expected_version": preview_replace["incoming"]["version"],
            },
        )
        assert replaced.status_code == 200
        replaced_project = replaced.json()["project"]
        assert replaced_project["rulesMeta"]["version"] == 5
        assert replaced_project["rulesMeta"]["ruleset"]["version"] == "1.1.0"
        assert replaced_project["rulesMeta"]["ruleset"]["mode"] == "replace"
        assert replaced_project["rulesMeta"]["ruleset"]["modified"] is False
        assert {item["label"] for item in replaced_project["rules"]["custom"]} == {"project_code", "contract_no"}
        assert replaced_project["rulesMeta"]["counts"]["customEnabled"] == 2
        assert {hit["label"] for hit in _api_hits(client, base, replaced_project)} == {"phone", "contract_no"}

        tampered = copy.deepcopy(payload)
        tampered["rules"][0]["priority"] = 111
        tamper_resp = client.post(f"{base}/rules/import-preview", json={"raw": tampered, "mode": "merge"})
        assert tamper_resp.status_code == 422
        assert tamper_resp.json()["error"]["code"] == "RULESET_CHECKSUM_MISMATCH"

        conflict_raw = _rule_incoming(payload, CONTRACT_NO)
        conflict_raw["rules"][0]["displayLabel"] = "不同显示名"
        conflict_preview = client.post(f"{base}/rules/import-preview", json={"raw": conflict_raw, "mode": "merge"})
        assert conflict_preview.status_code == 200 and conflict_preview.json()["canApply"] is False
        assert conflict_preview.json()["conflicts"][0]["code"] == "LABEL_CONFLICT"
        conflict_resp = client.post(f"{base}/rules/import", json={"raw": conflict_raw, "mode": "merge"})
        assert conflict_resp.status_code == 409 and conflict_resp.json()["error"]["code"] == "RULESET_CONFLICT"
        assert client.get(base).json()["rulesMeta"]["version"] == 5


def test_cli_rules_export_preview_import_history_and_rollback(tmp_path, capsys, monkeypatch):
    data = tmp_path / "cli-data"
    store = VaultStore(data)
    project = store.create_project("虚构命令行项目")
    source = tmp_path / "cli-memo.txt"
    source.write_text(TEXT, encoding="utf-8")
    store.add_record(project.id, temp_path=source, original_name="cli-memo.txt", fmt="txt")
    store.set_rules(project.id, {"custom": [PROJECT_CODE]})
    pid = project.id
    store.close()

    exported_path = tmp_path / "audit-rules.json"
    assert main([
        "--data-dir", str(data), "rules", "export", pid,
        "--ruleset-id", "audit_basic", "--version", "1.0.0", "--name", "命令行合成规则",
        "--description", "仅用于自动化测试", "--output", str(exported_path),
    ]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["output"] == str(exported_path)
    assert Path(summary["output"]).is_file() and summary["rulesetId"] == "audit_basic"
    payload = json.loads(exported_path.read_text(encoding="utf-8"))
    assert payload["checksum"] == summary["checksum"]

    incoming_raw = _rule_incoming(payload, CONTRACT_NO)
    incoming_path = tmp_path / "audit-rules-next.json"
    incoming_path.write_text(json.dumps(incoming_raw, ensure_ascii=False, indent=2), encoding="utf-8")

    assert main(["--data-dir", str(data), "rules", "preview", pid, "--input", str(incoming_path), "--mode", "merge"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["canApply"] is True and preview["changes"]["added"] == ["contract_no"]
    assert preview["preview"]["delta"] == 1
    incoming, _ = normalize_ruleset(incoming_raw)

    assert main([
        "--data-dir", str(data), "rules", "import", pid, "--input", str(incoming_path), "--mode", "merge",
        "--expected-checksum", incoming["checksum"], "--expected-version", incoming["version"],
    ]) == 0
    imported = json.loads(capsys.readouterr().out)
    assert imported["projectId"] == pid and imported["ruleVersion"] == 2
    assert imported["rulesMeta"]["ruleset"]["version"] == "1.1.0"
    assert imported["rulesMeta"]["counts"]["customEnabled"] == 2
    assert [item["version"] for item in imported["history"]["items"]] == [2, 1]

    assert main(["--data-dir", str(data), "rules", "history", pid]) == 0
    history = json.loads(capsys.readouterr().out)
    assert history["currentVersion"] == 2 and len(history["items"]) == 2
    assert history["items"][0]["current"] is True

    assert main(["--data-dir", str(data), "rules", "rollback", pid, "--to", "1"]) == 0
    rolled = json.loads(capsys.readouterr().out)
    assert rolled["ruleVersion"] == 3
    assert [item["version"] for item in rolled["history"]["items"]] == [3, 2, 1]
    assert rolled["rulesMeta"]["ruleset"] is None

    assert main(["--data-dir", str(data), "rules", "rollback", pid, "--to", "999"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    error = json.loads(captured.err)
    assert error["ok"] is False and error["code"] == "NOT_FOUND"

    # A preview that cannot apply returns exit code 2 and still prints the machine-readable preview.
    conflicting_path = tmp_path / "conflicting.json"
    conflicting_raw = _rule_incoming(payload, CONTRACT_NO)
    conflicting_raw["rules"][0]["pattern"] = r"PRJ-\d{5}"
    conflicting_raw["rules"][0].pop("id", None)
    conflicting_path.write_text(json.dumps(conflicting_raw, ensure_ascii=False), encoding="utf-8")
    assert main(["--data-dir", str(data), "rules", "preview", pid, "--input", str(conflicting_path), "--mode", "merge"]) == 2
    conflict_preview = json.loads(capsys.readouterr().out)
    assert conflict_preview["canApply"] is False
    assert conflict_preview["conflicts"][0]["code"] == "LABEL_CONFLICT"
