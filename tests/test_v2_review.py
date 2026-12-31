from __future__ import annotations

import json
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from offline_mask.vault.export import build_review_plan
from offline_mask.vault.store import ENGINES, VaultStore
from offline_mask.web.app import create_app


TOKEN = "pytest-v2-local-token"


@pytest.fixture
def app_env(tmp_path: Path):
    data_dir = tmp_path / "data"
    with TestClient(create_app(data_dir=data_dir, static_dir=tmp_path / "static", session_token=TOKEN)) as client:
        assert client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
        yield client, data_dir


def _project(client: TestClient, name: str = "虚构 v2 验收") -> str:
    response = client.post("/api/projects", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _upload(client: TestClient, pid: str, name: str, text: str) -> str:
    response = client.post(
        f"/api/projects/{pid}/records",
        files={"file": (name, text.encode("utf-8"), "text/plain")},
    )
    assert response.status_code == 201, response.text
    return response.json()["recordId"]


def _detail(client: TestClient, pid: str, rid: str) -> dict:
    response = client.get(f"/api/projects/{pid}/records/{rid}")
    assert response.status_code == 200, response.text
    return response.json()


def _plan(client: TestClient, pid: str) -> dict:
    response = client.get(f"/api/projects/{pid}/review-plan")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["schema"] == "offline-docmask/review-plan/2"
    assert payload["generatedFrom"] == "server"
    return payload


def _audit(data_dir: Path) -> list[dict]:
    path = data_dir / "audit.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_closed_category_is_reported_not_reviewed_and_export_remains_conservative(app_env):
    client, data_dir = app_env
    pid = _project(client, "类别关闭与保守报告")
    rid = _upload(
        client,
        pid,
        "联系方式.txt",
        "联系方式：手机 13800138000，邮箱 lin.xiaolan@example.test，身份证号 11010519491231002X。\n",
    )
    detail = _detail(client, pid, rid)
    by_value = {hit["value"]: hit for hit in detail["hits"]}
    assert set(by_value) == {"13800138000", "lin.xiaolan@example.test", "11010519491231002X"}
    assert all(hit["status"] == "accepted" for hit in by_value.values())

    plan = _plan(client, pid)
    assert plan["summary"]["status"] == "ready"
    assert plan["summary"]["canExport"] is True
    assert plan["summary"]["accepted"] == 3 and plan["summary"]["pending"] == 0
    assert plan["summary"]["totalCategories"] == 20
    assert plan["summary"]["recordCoverage"] == {"complete": 1}
    before_revision = plan["revision"]

    # Unknown category IDs are rejected instead of silently relaxing the policy.
    invalid = client.put(f"/api/projects/{pid}/categories", json={"categories": ["phone", "not-a-category"]})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "INVALID_CATEGORIES"
    assert _plan(client, pid)["categorySelection"] == plan["categorySelection"]

    saved = client.put(f"/api/projects/{pid}/categories", json={"categories": ["email", "id_card"]})
    assert saved.status_code == 200, saved.text
    assert set(saved.json()["categorySelection"]) == {"email", "id_card"}
    plan = _plan(client, pid)
    assert plan["revision"] > before_revision
    assert plan["summary"]["accepted"] == 2
    assert plan["summary"]["disabled"] == 1
    assert plan["summary"]["rejected"] == 0
    assert plan["summary"]["status"] == "ready" and plan["summary"]["canExport"] is True

    phone_category = next(item for item in plan["categories"] if item["id"] == "phone")
    assert phone_category["selected"] is False
    assert phone_category["counts"]["total"] == 1
    assert phone_category["counts"]["accepted"] == 1
    assert phone_category["counts"]["effective"] == 0
    assert phone_category["counts"]["disabled"] == 1

    # Closing a category changes the effective plan only. It must not rewrite the
    # individual human-review status or pretend the value left the copy.
    after = {hit["id"]: hit for hit in _detail(client, pid, rid)["hits"]}
    assert all(hit["status"] == "accepted" for hit in after.values())
    assert after[by_value["13800138000"]["id"]]["detailStatus"] == "disabled"
    assert after[by_value["13800138000"]["id"]]["enabled"] is False

    exported = client.post(f"/api/projects/{pid}/exports")
    assert exported.status_code == 201, exported.text
    result = exported.json()
    report = result["report"]
    assert report["schema"] == "offline-docmask/export-report/1"
    assert report["report_version"] == 2
    assert report["totals"]["hits"] == 3
    assert report["totals"]["replaced"] == 2
    assert report["totals"]["retained"] == 1
    assert report["safeForExternalAI"] is False
    assert "保留原文" in report["shareLabel"]
    assert any(risk["code"] == "RETAINED_TEXT" and risk["severity"] == "high" for risk in report["risks"])
    assert report["verification"]["status"] == "passed"
    assert report["verification"]["records"][0]["semantic"]["status"] == "passed"
    assert report["verification"]["records"][0]["semantic"]["survivingOriginals"] == 0

    redacted = client.get(f"/api/projects/{pid}/exports/{result['exportId']}/files/{rid}")
    assert redacted.status_code == 200
    body = redacted.content.decode("utf-8")
    assert "13800138000" in body
    assert "lin.xiaolan@example.test" not in body and "11010519491231002X" not in body

    manifest = json.loads(Path(result["manifestPath"]).read_text(encoding="utf-8"))
    assert manifest["verified"] is True
    assert manifest["reportVersion"] == 2
    assert manifest["verification"] == report["verification"]
    fetched_report = client.get(f"/api/projects/{pid}/exports/{result['exportId']}/report")
    assert fetched_report.status_code == 200
    assert fetched_report.json() == report

    # The category policy is durable, not a client-only filter.
    replay = VaultStore(data_dir)
    try:
        assert set(replay.get(pid).category_selection) == {"email", "id_card"}
    finally:
        replay.close()


def test_pending_review_blocks_export_then_batch_and_single_review_are_persisted(app_env):
    client, data_dir = app_env
    pid = _project(client, "待确认与批量审阅")
    rid = _upload(client, pid, "职责说明.txt", "张三负责项目实施，联系手机 13800138000。\n")
    detail = _detail(client, pid, rid)
    person = next(hit for hit in detail["hits"] if hit["label"] == "person_mention")
    phone = next(hit for hit in detail["hits"] if hit["value"] == "13800138000")
    assert person["status"] == "pending_review" and person["confidenceLevel"] == "medium"
    assert phone["status"] == "accepted"

    plan = _plan(client, pid)
    assert plan["summary"]["status"] == "blocked" and plan["summary"]["canExport"] is False
    assert plan["summary"]["pending"] == 1 and plan["summary"]["accepted"] == 1
    assert [item["code"] for item in plan["summary"]["blockers"]] == ["PENDING_REVIEW"]
    assert plan["records"][0]["reviewState"] == "pending"

    blocked = client.post(f"/api/projects/{pid}/exports")
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "EXPORT_PRECHECK_FAILED"
    assert "仍有 1 处待确认" in blocked.json()["error"]["message"]
    assert client.get(f"/api/projects/{pid}").json()["exports"] == []
    assert not list((data_dir / "runtime" / pid / "exports").glob("exp_*"))

    bad_status = client.post(
        f"/api/projects/{pid}/hits/review-batch", json={"hitIds": [person["id"]], "status": "pending_review"}
    )
    assert bad_status.status_code == 422 and bad_status.json()["error"]["code"] == "INVALID_STATUS"
    # A missing ID fails the whole request before any earlier hit is mutated.
    missing = client.post(
        f"/api/projects/{pid}/hits/review-batch",
        json={"hitIds": [person["id"], "hit_does_not_exist"], "status": "accepted"},
    )
    assert missing.status_code == 404
    assert next(hit for hit in _detail(client, pid, rid)["hits"] if hit["id"] == person["id"])["status"] == "pending_review"

    rejected = client.post(
        f"/api/projects/{pid}/hits/review-batch", json={"hitIds": [person["id"]], "status": "rejected"}
    )
    assert rejected.status_code == 200, rejected.text
    person = next(hit for hit in _detail(client, pid, rid)["hits"] if hit["id"] == person["id"])
    assert person["status"] == "rejected"
    plan = _plan(client, pid)
    assert plan["summary"]["pending"] == 0 and plan["summary"]["rejected"] == 1
    assert plan["summary"]["status"] == "ready" and plan["summary"]["canExport"] is True
    bulk_audit = [entry for entry in _audit(data_dir) if entry.get("action") == "hit.bulk_reviewed"]
    assert bulk_audit[-1]["accepted"] is False and bulk_audit[-1]["changed"] == 1

    # Explicit single-item review supports rejected and undo to pending; unknown
    # statuses are rejected without changing the project.
    undo = client.patch(f"/api/projects/{pid}/hits/{person['id']}/review", json={"status": "pending_review"})
    assert undo.status_code == 200, undo.text
    assert _plan(client, pid)["summary"]["status"] == "blocked"
    invalid = client.patch(f"/api/projects/{pid}/hits/{person['id']}/review", json={"status": "suggestion"})
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "INVALID_STATUS"
    accepted = client.patch(f"/api/projects/{pid}/hits/{person['id']}/review", json={"status": "accepted"})
    assert accepted.status_code == 200, accepted.text
    plan = _plan(client, pid)
    assert plan["summary"]["accepted"] == 2 and plan["summary"]["pending"] == 0 and plan["summary"]["canExport"] is True

    # A mixed batch with a duplicate reports the same final state once persisted.
    mixed = client.post(
        f"/api/projects/{pid}/hits/review-batch",
        json={"hitIds": [phone["id"], phone["id"], person["id"]], "status": "accepted"},
    )
    assert mixed.status_code == 200, mixed.text
    assert all(hit["status"] == "accepted" for hit in _detail(client, pid, rid)["hits"])

    # Manual marks remain protected: a batch "retain" removes the whole manual
    # mark instead of leaving a manual entry marked as rejected.
    unit = next(item for item in detail["units"] if "联系手机" in item["text"])
    start = unit["text"].index("项目实施")
    added = client.post(
        f"/api/projects/{pid}/records/{rid}/hits/manual",
        json={"unitId": unit["id"], "start": start, "end": start + len("项目实施")},
    )
    assert added.status_code == 201, added.text
    manual = next(hit for hit in added.json()["hits"] if hit["manual"])
    removed = client.post(
        f"/api/projects/{pid}/hits/review-batch", json={"hitIds": [manual["id"]], "status": "rejected"}
    )
    assert removed.status_code == 200, removed.text
    assert not any(hit["id"] == manual["id"] for hit in _detail(client, pid, rid)["hits"])

    # Review decisions survive reopening the encrypted Vault.
    replay = VaultStore(data_dir)
    try:
        loaded_record = replay.get(pid).records[rid]
        assert loaded_record.hits[person["id"]].status == "accepted"
        assert loaded_record.hits[phone["id"]].status == "accepted"
        assert manual["id"] not in loaded_record.hits
    finally:
        replay.close()


def test_review_history_restore_can_return_to_prior_status_atomically(app_env):
    client, data_dir = app_env
    pid = _project(client, "审阅撤销与重做")
    rid = _upload(client, pid, "职责说明.txt", "张三负责项目实施，联系手机 13800138000。\n")
    detail = _detail(client, pid, rid)
    person = next(hit for hit in detail["hits"] if hit["label"] == "person_mention")
    phone = next(hit for hit in detail["hits"] if hit["value"] == "13800138000")
    assert person["status"] == "pending_review" and phone["status"] == "accepted"

    accepted = client.patch(
        f"/api/projects/{pid}/hits/{person['id']}/review", json={"status": "accepted"}
    )
    assert accepted.status_code == 200, accepted.text
    before_revision = _plan(client, pid)["revision"]

    # Invalid or unknown IDs never partially restore an earlier item.
    invalid = client.post(
        f"/api/projects/{pid}/hits/review-restore",
        json={"items": [
            {"hitId": person["id"], "status": "pending_review"},
            {"hitId": phone["id"], "status": "not-a-status"},
        ]},
    )
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "INVALID_STATUS"
    missing = client.post(
        f"/api/projects/{pid}/hits/review-restore",
        json={"items": [
            {"hitId": person["id"], "status": "pending_review"},
            {"hitId": "hit_does_not_exist", "status": "accepted"},
        ]},
    )
    assert missing.status_code == 404
    unchanged = {hit["id"]: hit["status"] for hit in _detail(client, pid, rid)["hits"]}
    assert unchanged == {person["id"]: "accepted", phone["id"]: "accepted"}
    assert _plan(client, pid)["revision"] == before_revision

    # Undo restores accepted->pending and accepted->rejected in one persisted action.
    restored = client.post(
        f"/api/projects/{pid}/hits/review-restore",
        json={"items": [
            {"hitId": person["id"], "status": "pending_review"},
            {"hitId": phone["id"], "status": "rejected"},
        ]},
    )
    assert restored.status_code == 200, restored.text
    after = {hit["id"]: hit["status"] for hit in _detail(client, pid, rid)["hits"]}
    assert after == {person["id"]: "pending_review", phone["id"]: "rejected"}
    plan = _plan(client, pid)
    assert plan["summary"]["pending"] == 1 and plan["summary"]["rejected"] == 1
    audit = [entry for entry in _audit(data_dir) if entry.get("action") == "hit.reviews_restored"]
    assert audit and audit[-1]["changed"] == 2

    # Low-confidence suggestions are read-only in normal review, but undo can
    # restore that exact auto-detected state and redo can move forward again.
    client.patch(f"/api/projects/{pid}/hits/{person['id']}/review", json={"status": "accepted"})
    restore_suggestion = client.post(
        f"/api/projects/{pid}/hits/review-restore",
        json={"items": [{"hitId": person["id"], "status": "suggestion"}]},
    )
    assert restore_suggestion.status_code == 200, restore_suggestion.text
    person_after = next(hit for hit in _detail(client, pid, rid)["hits"] if hit["id"] == person["id"])
    assert person_after["status"] == "suggestion"
    assert client.patch(
        f"/api/projects/{pid}/hits/{person['id']}/review", json={"status": "suggestion"}
    ).status_code == 422

    replay = VaultStore(data_dir)
    try:
        assert replay.get(pid).records[rid].hits[person["id"]].status == "suggestion"
        assert replay.get(pid).records[rid].hits[phone["id"]].status == "rejected"
    finally:
        replay.close()


def test_pending_in_closed_category_does_not_confirm_it_but_never_claims_safe(app_env):
    client, _ = app_env
    pid = _project(client, "关闭类别不自动确认")
    rid = _upload(client, pid, "说明.txt", "张三负责项目实施，联系手机 13800138000。\n")
    assert _plan(client, pid)["summary"]["status"] == "blocked"
    saved = client.put(f"/api/projects/{pid}/categories", json={"categories": ["phone"]})
    assert saved.status_code == 200, saved.text

    plan = _plan(client, pid)
    person_category = next(item for item in plan["categories"] if item["id"] == "person")
    assert person_category["selected"] is False
    assert person_category["counts"]["pending"] == 1
    assert person_category["counts"]["pendingIncluded"] == 0
    assert person_category["counts"]["accepted"] == 0
    assert plan["summary"]["pending"] == 0 and plan["summary"]["accepted"] == 1
    assert plan["summary"]["canExport"] is True
    assert plan["records"][0]["pendingIncluded"] == 0
    assert next(hit for hit in _detail(client, pid, rid)["hits"] if hit["label"] == "person_mention")["status"] == "pending_review"

    exported = client.post(f"/api/projects/{pid}/exports")
    assert exported.status_code == 201, exported.text
    report = exported.json()["report"]
    assert report["totals"]["replaced"] == 1 and report["totals"]["retained"] == 1
    assert report["safeForExternalAI"] is False
    body = client.get(f"/api/projects/{pid}/exports/{exported.json()['exportId']}/files/{rid}").content.decode("utf-8")
    assert "13800138000" not in body
    assert "张三负责" in body


def test_safe_export_report_semantics_restore_and_missing_legacy_summary(app_env):
    client, _ = app_env
    pid = _project(client, "安全导出与摘要")
    original = "联系方式：手机 13800138000，邮箱 lin.xiaolan@example.test。\n"
    rid = _upload(client, pid, "联系.txt", original)
    exported = client.post(f"/api/projects/{pid}/exports")
    assert exported.status_code == 201, exported.text
    result = exported.json()
    report = result["report"]
    assert report["report_version"] == 2
    assert report["totals"]["replaced"] == 2 and report["totals"]["retained"] == 0
    assert report["safeForExternalAI"] is True
    assert "已完成替换" in report["shareLabel"]
    assert not any(risk["code"] == "RETAINED_TEXT" for risk in report["risks"])
    semantic = report["verification"]["records"][0]["semantic"]
    assert semantic["status"] == "passed" and semantic["survivingOriginals"] == 0
    assert semantic["checkedOriginals"] == 2 and semantic["units"] >= 1
    assert report["verification"]["records"][0]["status"] == "passed"
    assert report["rules"]["checksum"]

    redacted_response = client.get(f"/api/projects/{pid}/exports/{result['exportId']}/files/{rid}")
    assert redacted_response.status_code == 200
    redacted = redacted_response.content.decode("utf-8")
    assert "13800138000" not in redacted and "lin.xiaolan@example.test" not in redacted
    restored = client.post(f"/api/projects/{pid}/restore", json={"text": redacted, "exportId": result["exportId"]})
    assert restored.status_code == 200, restored.text
    assert restored.json()["text"] == original

    report_path = Path(result["manifestPath"]).parent / "report.json"
    assert report_path.is_file()
    report_path.unlink()
    missing = client.get(f"/api/projects/{pid}/exports/{result['exportId']}/report")
    assert missing.status_code == 404
    assert "没有可读摘要" in missing.json()["error"]["message"]
    # Older exports must not regain a fabricated passing summary in the project list.
    listed = client.get(f"/api/projects/{pid}").json()["exports"]
    assert listed[0]["exportId"] == result["exportId"] and not listed[0].get("report")


def test_semantic_recheck_failure_is_atomic_and_retry_after_restore_succeeds(app_env, monkeypatch):
    client, data_dir = app_env
    pid = _project(client, "语义复检回滚")
    rid = _upload(client, pid, "手机.txt", "联系电话 13800138000。\n")
    engine = ENGINES["txt"]

    def leaky_extract(path, *, display_name: str = ""):
        return types.SimpleNamespace(
            units=[types.SimpleNamespace(text="联系电话 13800138000。")], adapter="fake-leaky-reparse"
        )

    with monkeypatch.context() as patch:
        patch.setattr(engine, "extract", leaky_extract)
        failed = client.post(f"/api/projects/{pid}/exports")
    assert failed.status_code == 422
    assert failed.json()["error"]["code"] == "EXPORT_SEMANTIC_RECHECK_FAILED"
    assert "语义复扫仍发现" in failed.json()["error"]["message"]
    assert client.get(f"/api/projects/{pid}").json()["exports"] == []
    export_root = data_dir / "runtime" / pid / "exports"
    assert not list(export_root.glob("exp_*"))
    assert not list(export_root.glob(".staging-*"))

    # With the real parser back, the same project can be exported. The previous
    # failure left no draft artifacts or export record that could be mistaken as done.
    retried = client.post(f"/api/projects/{pid}/exports")
    assert retried.status_code == 201, retried.text
    report = retried.json()["report"]
    assert report["safeForExternalAI"] is True
    assert report["verification"]["records"][0]["semantic"]["parser"] != "fake-leaky-reparse"
    redacted = client.get(f"/api/projects/{pid}/exports/{retried.json()['exportId']}/files/{rid}").content
    assert b"13800138000" not in redacted


def test_unchecked_coverage_blocks_plan_and_empty_project_is_not_exportable(app_env):
    client, data_dir = app_env
    empty_pid = _project(client, "空项目")
    empty = _plan(client, empty_pid)
    assert empty["summary"]["status"] == "empty" and empty["summary"]["canExport"] is False

    pid = _project(client, "未检查区域")
    rid = _upload(client, pid, "扫描说明.txt", "联系电话 13800138000。\n")
    assert _plan(client, pid)["summary"]["recordCoverage"] == {"complete": 1}

    replay = VaultStore(data_dir)
    try:
        project = replay.get(pid)
        project.records[rid].extraction.warnings.append("第 2 页 OCR 未识别，可能仍有未被检查的文字")
        plan = build_review_plan(project)
    finally:
        replay.close()
    assert plan["summary"]["status"] == "blocked" and plan["summary"]["canExport"] is False
    assert any(item["code"] == "UNCHECKED_REGIONS" for item in plan["summary"]["blockers"])
    record = plan["records"][0]
    assert record["coverage"]["status"] == "partial"
    assert record["reviewState"] == "partial"
    assert record["coverage"]["issues"] == ["第 2 页 OCR 未识别，可能仍有未被检查的文字"]
