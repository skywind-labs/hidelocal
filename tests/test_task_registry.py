from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from offline_mask.domain.errors import AppError
from offline_mask.domain.task_control import cancellation_scope, checkpoint
from offline_mask.engines.image import ImageEngine
from offline_mask.vault import export as export_module
from offline_mask.web.app import create_app

TOKEN = "pytest-task-session-token"


def _client(tmp_path: Path) -> TestClient:
    app = create_app(tmp_path, session_token=TOKEN)
    test_client = TestClient(app)
    assert test_client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
    return test_client


def _wait_terminal(client: TestClient, task_id: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = client.get(f"/api/tasks/{task_id}").json()
        if state["status"] in {"succeeded", "failed", "cancelled"}:
            return state
        threading.Event().wait(0.01)
    raise AssertionError("task did not reach a terminal state before deadline")


class _SlowTextEngine:
    def __init__(self, inner, started: threading.Event, release: threading.Event):
        self.inner = inner
        self.started = started
        self.release = release

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def render(self, source, dest, *, edits_by_unit):
        self.started.set()
        if not self.release.wait(5):
            raise RuntimeError("test gate timed out")
        return self.inner.render(source, dest, edits_by_unit=edits_by_unit)

    def verify(self, *args, **kwargs):
        return self.inner.verify(*args, **kwargs)


def test_background_export_progress_and_cancel_cleans_staging(tmp_path: Path, monkeypatch):
    started = threading.Event()
    release = threading.Event()
    monkeypatch.setitem(export_module.ENGINES, "txt", _SlowTextEngine(export_module.ENGINES["txt"], started, release))
    with _client(tmp_path) as client:
        created = client.post("/api/projects", json={"name": "后台取消验收", "keywords": ["星海计划"]})
        assert created.status_code == 201
        pid = created.json()["id"]
        source = "内部资料：星海计划，联系电话 13800138000。均为虚构数据。\n"
        uploaded = client.post(f"/api/projects/{pid}/records", files={"file": ("虚构通知.txt", source.encode("utf-8"), "text/plain")})
        assert uploaded.status_code == 201, uploaded.text

        accepted = client.post("/api/tasks/exports", json={"projectId": pid})
        assert accepted.status_code == 202, accepted.text
        task = accepted.json()
        assert task["status"] == "queued" and task["cancellable"] is True
        assert started.wait(3), "background worker never started the txt engine"

        running = client.get(f"/api/tasks/{task['taskId']}").json()
        assert running["status"] == "running"
        assert running["progress"]["total"] == 1
        assert "正在物理脱敏" in running["progress"]["label"]

        cancelling = client.post(f"/api/tasks/{task['taskId']}/cancel")
        assert cancelling.status_code == 200
        assert cancelling.json()["status"] == "cancelling"
        release.set()
        final = _wait_terminal(client, task["taskId"])
        assert final["status"] == "cancelled"
        assert final["cancellable"] is False
        assert final["finishedAt"] is not None

        store = client.app.state.store
        exports_dir = store.runtime_dir / pid / "exports"
        assert exports_dir.is_dir()
        assert list(exports_dir.iterdir()) == [], "cancelled export must not publish or leave staging"
        project = client.get(f"/api/projects/{pid}").json()
        assert not project.get("lastExportId")
        assert project.get("exports", []) == []

        # 终态任务重复取消不应倒退为 cancelling；成功任务仅返回本机导出回执。
        assert client.post(f"/api/tasks/{task['taskId']}/cancel").json()["status"] == "cancelled"
        second = client.post("/api/tasks/exports", json={"projectId": pid}).json()
        done = _wait_terminal(client, second["taskId"])
        assert done["status"] == "succeeded", done
        assert done["progress"]["completed"] == done["progress"]["total"] == 1
        assert done["result"]["exportId"].startswith("exp_")
        assert done["result"]["project"]["stats"]["accepted"] >= 2
        assert len(list(exports_dir.iterdir())) == 1
        assert client.post(f"/api/tasks/{second['taskId']}/cancel").json()["status"] == "succeeded"


def test_task_routes_require_session_validate_project_and_unknown_id(tmp_path: Path):
    with _client(tmp_path) as client:
        missing = client.post("/api/tasks/exports", json={"projectId": "prj_missing"})
        assert missing.status_code == 404
        unknown = client.get("/api/tasks/task_missing")
        assert unknown.status_code == 404
        assert client.post("/api/tasks/task_missing/cancel").status_code == 404
        client.cookies.clear()
        assert client.get("/api/tasks/task_missing").status_code == 401
        assert client.post("/api/tasks/exports", json={"projectId": "prj_missing"}).status_code == 401


def test_image_engine_checks_thread_local_cancel_signal_during_render(tmp_path: Path):
    source = tmp_path / "合成两帧.png"
    Image.new("RGB", (32, 24), "white").save(source)
    destination = tmp_path / "out.png"
    checkpoints = 0

    def cancel_after_two_checks() -> bool:
        nonlocal checkpoints
        checkpoints += 1
        return checkpoints >= 3

    # 没有任务作用域时，安全点是空操作（客户端导入/独立引擎调用保持兼容）。
    checkpoint()
    with cancellation_scope(cancel_after_two_checks):
        with pytest.raises(AppError) as caught:
            ImageEngine("png").render(source, destination, edits_by_unit={})
    assert caught.value.code == "TASK_CANCELLED"
    assert checkpoints == 3
    assert not destination.exists(), "取消后不应留下完成或部分写入的导出文件"
    # 作用域退出后信号恢复，不泄漏到其他线程或后续导出。
    checkpoint()
