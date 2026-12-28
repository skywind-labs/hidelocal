from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from offline_mask.domain.errors import AppError
from offline_mask.vault import export as export_module
from offline_mask.web.app import create_app
from offline_mask.web.tasks import TaskRegistry

TOKEN = "pytest-efficiency-session-token"


def _client(tmp_path: Path) -> TestClient:
    client = TestClient(create_app(tmp_path, session_token=TOKEN))
    assert client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
    return client


def _wait_terminal(client: TestClient, task_id: str, timeout: float = 8.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = client.get(f"/api/tasks/{task_id}").json()
        if state["status"] in {"succeeded", "failed", "cancelled", "interrupted"}:
            return state
        threading.Event().wait(0.02)
    raise AssertionError("task did not reach a terminal state before deadline")


def _project_with_text(client: TestClient) -> tuple[str, str, list[dict]]:
    created = client.post(
        "/api/projects",
        json={"name": "优化包验收（虚构）", "keywords": ["星海计划"]},
    )
    assert created.status_code == 201
    pid = created.json()["id"]
    source = "内部资料：星海计划，联系电话 13800138000。均为虚构数据。\n"
    uploaded = client.post(
        f"/api/projects/{pid}/records",
        files={"file": ("虚构通知.txt", source.encode("utf-8"), "text/plain")},
    )
    assert uploaded.status_code == 201, uploaded.text
    rid = uploaded.json()["recordId"]
    detail = client.get(f"/api/projects/{pid}/records/{rid}").json()
    return pid, rid, detail["hits"]


def test_redacted_preview_report_and_retained_risk(tmp_path: Path):
    with _client(tmp_path) as client:
        pid, rid, hits = _project_with_text(client)
        by_value = {hit["value"]: hit for hit in hits}
        phone = by_value["13800138000"]

        before = client.get(f"/api/projects/{pid}/records/{rid}/redacted")
        assert before.status_code == 200, before.text
        plan = before.json()
        assert plan["summary"]["replaced"] == 2
        assert plan["summary"]["retained"] == 0
        assert plan["summary"]["modes"]["alias"] == 2
        text_before = "\n".join(unit["text"] for unit in plan["units"])
        assert "13800138000" not in text_before
        assert "星海计划" not in text_before
        assert phone["alias"] in text_before
        # 预览是只读计算，不产出版本、导出或副本。
        unchanged = client.get(f"/api/projects/{pid}").json()
        assert unchanged["revision"] == before.json()["revision"]
        assert unchanged["exports"] == []

        rejected = client.patch(f"/api/projects/{pid}/hits/{phone['id']}", json={"accepted": False})
        assert rejected.status_code == 200, rejected.text
        after = client.get(f"/api/projects/{pid}/records/{rid}/redacted").json()
        assert after["summary"]["replaced"] == 1
        assert after["summary"]["retained"] == 1
        text_after = "\n".join(unit["text"] for unit in after["units"])
        assert "13800138000" in text_after
        assert "星海计划" not in text_after
        assert after["revision"] == rejected.json()["revision"]

        accepted = client.post("/api/tasks/exports", json={"projectId": pid}).json()
        finished = _wait_terminal(client, accepted["taskId"])
        assert finished["status"] == "succeeded", finished
        result = finished["result"]
        report = result["report"]
        assert report["schema"] == "offline-docmask/export-report/1"
        assert report["exportId"] == result["exportId"]
        assert report["totals"] == {
            "files": 1,
            "hits": 2,
            "replaced": 1,
            "retained": 1,
            "removedWithCarrier": 0,
            "manualReplaced": 0,
            "modes": {"alias": 1, "partial": 0, "full": 0, "blank": 0},
        }
        assert report["safeForExternalAI"] is False
        assert "保留原文" in report["shareLabel"]
        assert report["risks"][0]["code"] == "RETAINED_TEXT"
        assert report["risks"][0]["severity"] == "high"
        assert report["risks"][0]["count"] == 1
        assert report["byLabel"] == [{"label": "自定义关键词", "count": 1}]
        # 已完成任务的跨重启摘要是安全计数，不重复保存完整结果或原值。
        summary = finished["resultSummary"]
        assert summary["replacedCount"] == 1 and summary["retainedCount"] == 1
        assert summary["fileCount"] == 1 and summary["exportId"] == result["exportId"]
        persisted_tasks = (client.app.state.store.runtime_dir / "tasks.json").read_text(encoding="utf-8")
        assert "13800138000" not in persisted_tasks and "虚构通知.txt" not in persisted_tasks
        assert '"result":' not in persisted_tasks

        route_report = client.get(f"/api/projects/{pid}/exports/{result['exportId']}/report")
        assert route_report.status_code == 200
        assert route_report.json() == report
        assert "13800138000" not in json.dumps(report, ensure_ascii=False)
        # 导出的文本应与最后一次预览完全一致。
        exported = client.get(
            f"/api/projects/{pid}/exports/{result['exportId']}/files/{rid}"
        )
        assert exported.status_code == 200
        assert exported.content.decode("utf-8") == text_after

        # 历史导出缺少摘要时明确提示重新生成。
        report_file = Path(result["manifestPath"]).parent / "report.json"
        report_file.unlink()
        missing = client.get(f"/api/projects/{pid}/exports/{result['exportId']}/report")
        assert missing.status_code == 404
        assert "重新生成" in missing.json()["error"]["message"]

        # 成功任务不能重复入队；未知任务和未过滤的列表均受会话保护。
        assert client.post(f"/api/tasks/{accepted['taskId']}/retry").status_code == 409
        assert client.post("/api/tasks/task_missing/retry").status_code == 404
        listing = client.get(f"/api/tasks?projectId={pid}")
        assert listing.status_code == 200
        assert [task["taskId"] for task in listing.json()["tasks"]] == [accepted["taskId"]]
        client.cookies.clear()
        assert client.get("/api/tasks").status_code == 401
        assert client.get(f"/api/projects/{pid}/records/{rid}/redacted").status_code == 401


def test_failed_background_export_retries_as_new_task(tmp_path: Path, monkeypatch):
    original = export_module.export_project
    with _client(tmp_path) as client:
        pid, _, _ = _project_with_text(client)

        def fail_once(*args, **kwargs):
            raise AppError("模拟本机导出失败（虚构测试）", code="SYNTHETIC_FAIL", status_code=500)

        monkeypatch.setattr(export_module, "export_project", fail_once)
        first = client.post("/api/tasks/exports", json={"projectId": pid}).json()
        failed = _wait_terminal(client, first["taskId"])
        assert failed["status"] == "failed"
        assert failed["error"]["code"] == "SYNTHETIC_FAIL"
        assert failed["cancellable"] is False

        # 失败任务未发布任何副本，仍保留失败记录供用户决定是否重试。
        assert client.get(f"/api/projects/{pid}").json()["exports"] == []
        listed = client.get(f"/api/tasks?projectId={pid}").json()["tasks"]
        assert [task["status"] for task in listed] == ["failed"]

        monkeypatch.setattr(export_module, "export_project", original)
        retried = client.post(f"/api/tasks/{first['taskId']}/retry")
        assert retried.status_code == 202, retried.text
        second = retried.json()
        assert second["taskId"] != first["taskId"]
        assert second["retryOf"] == first["taskId"]
        completed = _wait_terminal(client, second["taskId"])
        assert completed["status"] == "succeeded", completed
        assert completed["result"]["report"]["totals"]["replaced"] == 2
        listing = client.get(f"/api/tasks?projectId={pid}").json()["tasks"]
        assert {task["status"] for task in listing} == {"failed", "succeeded"}
        # 失败任务保留可按需再次发起；已成功的任务不可重复入队（上一测试覆盖）。
        assert client.post(f"/api/tasks/{second['taskId']}/retry").status_code == 409
        # 重试只生成一个新修订，旧失败不会发布半成品。
        project = client.get(f"/api/projects/{pid}").json()
        assert len(project["exports"]) == 1
        assert project["lastExportId"] == completed["result"]["exportId"]


def test_task_metadata_restart_marks_active_interrupted_without_replay(tmp_path: Path):
    state = tmp_path / "queue" / "tasks.json"
    state.parent.mkdir()
    raw = {
        "schema": "offline-docmask/task-queue/1",
        "tasks": [
            {
                "taskId": "task_running",
                "kind": "export",
                "projectId": "prj_demo",
                "status": "running",
                "createdAt": "2026-01-01T00:00:00+00:00",
                "startedAt": "2026-01-01T00:00:01+00:00",
                "finishedAt": None,
                "progress": {"completed": 1, "total": 3, "label": "不应持久化正文"},
                "result": {"shouldNotAppear": "untrusted-old-result"},
                "error": None,
            },
            {
                "taskId": "task_done",
                "kind": "export",
                "projectId": "prj_demo",
                "status": "succeeded",
                "createdAt": "2026-01-01T00:00:00+00:00",
                "startedAt": "2026-01-01T00:00:01+00:00",
                "finishedAt": "2026-01-01T00:00:02+00:00",
                "progress": {"completed": 1, "total": 1, "label": "done"},
                "resultSummary": {"exportId": "exp_demo", "fileCount": 1, "replacedCount": 2},
                "error": None,
            },
        ],
    }
    state.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    registry = TaskRegistry(state_path=state)
    interrupted = registry.get("task_running")
    assert interrupted is not None
    assert interrupted["status"] == "interrupted"
    assert interrupted["result"] is None
    assert interrupted["cancellable"] is False
    assert interrupted["finishedAt"] is not None
    assert interrupted["error"]["code"] == "TASK_INTERRUPTED"
    assert interrupted["error"]["statusCode"] == 409
    assert interrupted["progress"]["label"] == "上次退出时任务中断，可重新执行"
    done = registry.get("task_done")
    assert done is not None and done["status"] == "succeeded" and done["result"] is None
    assert done["resultSummary"] == {"exportId": "exp_demo", "fileCount": 1, "replacedCount": 2}
    persisted = json.loads(state.read_text(encoding="utf-8"))
    assert persisted["schema"] == "offline-docmask/task-queue/1"
    by_id = {task["taskId"]: task for task in persisted["tasks"]}
    assert by_id["task_running"]["status"] == "interrupted"
    assert by_id["task_running"]["progress"]["label"] == "任务在上一进程中断"
    assert "result" not in by_id["task_running"] and "result" not in by_id["task_done"]
    assert "不应持久化正文" not in state.read_text(encoding="utf-8")
    assert "untrusted-old-result" not in state.read_text(encoding="utf-8")

    # 损坏的状态文件被安全忽略，不影响新任务登记。
    broken = tmp_path / "broken.json"
    broken.write_text("{not-json", encoding="utf-8")
    fresh = TaskRegistry(state_path=broken)
    assert fresh.list() == []
