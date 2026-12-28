from __future__ import annotations

"""本机后台任务登记表：串行执行本机导出，不接收任意代码或命令。

重启后只恢复任务元数据，不恢复原值、文件名或已完成任务的正文结果。
"""

from collections import OrderedDict
from collections.abc import Callable
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import queue
import threading
import uuid
from typing import Any

from ..domain.errors import AppError


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class TaskRegistry:
    """单工作线程 FIFO 队列；取消为协作式，在下一个安全检查点生效。"""

    TERMINAL = {"succeeded", "failed", "cancelled", "interrupted"}
    ACTIVE = {"queued", "running", "cancelling"}
    _PERSISTED_STATUSES = TERMINAL | {"queued", "running"}

    def __init__(self, max_tasks: int = 100, state_path: Path | None = None) -> None:
        self._max_tasks = max_tasks
        self._state_path = Path(state_path) if state_path is not None else None
        self._lock = threading.Lock()
        self._tasks: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._events: dict[str, threading.Event] = {}
        self._jobs: queue.Queue[tuple[str, threading.Event, Callable[[Callable[[int, int, str], None], Callable[[], bool]], Any]] | None] = queue.Queue()
        if self._state_path is not None:
            self._load()
        self._worker = threading.Thread(target=self._consume, name="offline-mask-queue", daemon=True)
        self._worker.start()

    # ------------------------------------------------------------- persistence
    def _load(self) -> None:
        assert self._state_path is not None
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
            stored = raw.get("tasks", []) if isinstance(raw, dict) else []
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(stored, list):
            return
        changed = False
        for item in stored[-self._max_tasks :]:
            if not isinstance(item, dict):
                continue
            task_id = item.get("taskId")
            if not isinstance(task_id, str) or not task_id or task_id in self._tasks:
                continue
            status = item.get("status", "interrupted")
            if status not in self._PERSISTED_STATUSES:
                status = "failed"
            progress = item.get("progress") if isinstance(item.get("progress"), dict) else {}
            error = item.get("error") if isinstance(item.get("error"), dict) else None
            task: dict[str, Any] = {
                "taskId": task_id,
                "kind": str(item.get("kind") or "export")[:40],
                "projectId": item.get("projectId") if isinstance(item.get("projectId"), str) else None,
                "retryOf": item.get("retryOf") if isinstance(item.get("retryOf"), str) else None,
                "status": status,
                "createdAt": str(item.get("createdAt") or _now()),
                "startedAt": item.get("startedAt") if isinstance(item.get("startedAt"), str) else None,
                "finishedAt": item.get("finishedAt") if isinstance(item.get("finishedAt"), str) else None,
                "progress": {
                    "completed": max(0, int(progress.get("completed") or 0)),
                    "total": max(0, int(progress.get("total") or 0)),
                    "label": str(progress.get("label") or "")[:120],
                },
                "result": None,
                "resultSummary": item.get("resultSummary") if isinstance(item.get("resultSummary"), dict) else None,
                "error": error,
            }
            if status in {"queued", "running"}:
                # 进程退出时未完成的任务不可静默重放；保留记录，由用户决定是否重试。
                task["status"] = "interrupted"
                task["finishedAt"] = _now()
                task["progress"]["label"] = "上次退出时任务中断，可重新执行"
                task["error"] = {
                    "code": "TASK_INTERRUPTED",
                    "message": "上次退出时任务尚未完成；原文件与已发布的导出保持原状，可按需重新执行。",
                    "statusCode": 409,
                }
                task["resultSummary"] = None
                changed = True
            self._tasks[task_id] = task
        if changed:
            with self._lock:
                self._persist_locked()

    def _persisted_task(self, task: dict[str, Any]) -> dict[str, Any]:
        """只落盘不含原文/文件名/结果正文的任务元数据。"""

        status = task["status"]
        if status == "running":
            label = "任务执行中"
        elif status == "queued":
            label = "等待本机队列"
        elif status == "succeeded":
            label = "任务已完成"
        elif status == "cancelled":
            label = "任务已取消"
        elif status == "failed":
            label = "任务执行失败"
        else:
            label = "任务在上一进程中断"
        error = None
        if status == "failed":
            error = {"code": "TASK_FAILED_PERSISTED", "message": "上次任务执行失败，可按需重试。", "statusCode": 500}
        elif task.get("error"):
            error = {
                "code": str(task["error"].get("code") or "TASK_FAILED"),
                "message": str(task["error"].get("message") or "任务未完成")[:180],
                "statusCode": int(task["error"].get("statusCode") or 500),
            }
        return {
            "taskId": task["taskId"],
            "kind": task["kind"],
            "projectId": task.get("projectId"),
            "retryOf": task.get("retryOf"),
            "status": status if status != "cancelling" else "running",
            "createdAt": task["createdAt"],
            "startedAt": task["startedAt"],
            "finishedAt": task["finishedAt"],
            "progress": {
                "completed": max(0, int(task["progress"].get("completed") or 0)),
                "total": max(0, int(task["progress"].get("total") or 0)),
                "label": label,
            },
            "resultSummary": task.get("resultSummary"),
            "error": error,
        }

    def _persist_locked(self) -> None:
        if self._state_path is None:
            return
        payload = {"schema": "offline-docmask/task-queue/1", "tasks": [self._persisted_task(t) for t in self._tasks.values()]}
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self._state_path.with_name(
                f".{self._state_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
            )
            temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            try:
                os.chmod(temp, 0o600)
            except OSError:
                pass
            os.replace(temp, self._state_path)
        except OSError:
            # 任务元数据落盘失败不应影响正在进行的导出；现有任务状态仍在内存中。
            return

    # ---------------------------------------------------------------- snapshots
    def _snapshot_locked(self, task: dict[str, Any]) -> dict[str, Any]:
        queue_position = None
        if task["status"] == "queued":
            queued = [t["taskId"] for t in self._tasks.values() if t["status"] == "queued"]
            if task["taskId"] in queued:
                queue_position = queued.index(task["taskId"]) + 1
        return {
            "taskId": task["taskId"],
            "kind": task["kind"],
            "projectId": task.get("projectId"),
            "retryOf": task.get("retryOf"),
            "status": task["status"],
            "createdAt": task["createdAt"],
            "startedAt": task["startedAt"],
            "finishedAt": task["finishedAt"],
            "progress": dict(task["progress"]),
            "result": task["result"],
            "resultSummary": dict(task["resultSummary"]) if task.get("resultSummary") else None,
            "error": dict(task["error"]) if task["error"] else None,
            "cancellable": task["status"] in {"queued", "running"},
            "queuePosition": queue_position,
        }

    def _prune_locked(self) -> None:
        while len(self._tasks) > self._max_tasks:
            victim = None
            for task_id, task in self._tasks.items():
                if task["status"] in self.TERMINAL:
                    victim = task_id
                    break
            if victim is None:
                break
            self._tasks.pop(victim, None)
            self._events.pop(victim, None)

    # ------------------------------------------------------------------ worker
    def _consume(self) -> None:
        while True:
            job = self._jobs.get()
            if job is None:
                self._jobs.task_done()
                return
            task_id, event, runner = job
            try:
                self._run_job(task_id, event, runner)
            finally:
                self._jobs.task_done()

    def _run_job(self, task_id: str, event: threading.Event, runner: Callable[[Callable[[int, int, str], None], Callable[[], bool]], Any]) -> None:
        with self._lock:
            current = self._tasks.get(task_id)
            if current is None:
                return
            if event.is_set() or current["status"] == "cancelling":
                current["status"] = "cancelled"
                current["finishedAt"] = _now()
                current["progress"]["label"] = "任务在开始前已取消"
                self._persist_locked()
                return
            current["status"] = "running"
            current["startedAt"] = _now()
            current["progress"]["label"] = "任务已开始"
            self._persist_locked()

        def report(completed: int, total: int, label: str) -> None:
            if event.is_set():
                return
            with self._lock:
                current = self._tasks.get(task_id)
                if current is not None and current["status"] in {"queued", "running"}:
                    current["progress"] = {
                        "completed": max(0, int(completed)),
                        "total": max(0, int(total)),
                        "label": str(label)[:240],
                    }
                    self._persist_locked()

        try:
            result = runner(report, event.is_set)
        except AppError as exc:
            with self._lock:
                current = self._tasks.get(task_id)
                if current is not None:
                    if exc.code == "TASK_CANCELLED":
                        current["status"] = "cancelled"
                        current["progress"]["label"] = "任务已取消，临时文件已清理"
                    else:
                        current["status"] = "failed"
                        current["error"] = {"code": exc.code, "message": exc.message, "statusCode": exc.status_code}
                    current["finishedAt"] = _now()
                self._persist_locked()
        except Exception:
            # 后台线程不把原始异常细节（可能包含本机路径或正文）返回给界面。
            with self._lock:
                current = self._tasks.get(task_id)
                if current is not None:
                    current["status"] = "failed"
                    current["error"] = {"code": "TASK_FAILED", "message": "本机任务执行失败，请检查文件状态后重试", "statusCode": 500}
                    current["finishedAt"] = _now()
                self._persist_locked()
        else:
            with self._lock:
                current = self._tasks.get(task_id)
                if current is not None:
                    current["status"] = "succeeded"
                    current["result"] = result
                    current["finishedAt"] = _now()
                    current["progress"]["completed"] = current["progress"]["total"]
                    current["progress"]["label"] = "任务已完成"
                    if isinstance(result, dict):
                        summary: dict[str, Any] = {}
                        if isinstance(result.get("exportId"), str):
                            summary["exportId"] = result["exportId"]
                        for key in ("revision", "entityCount"):
                            if isinstance(result.get(key), int):
                                summary[key] = result[key]
                        if isinstance(result.get("files"), list):
                            summary["fileCount"] = len(result["files"])
                        if isinstance(result.get("warnings"), list):
                            summary["warningCount"] = len(result["warnings"])
                        report_data = result.get("report")
                        if isinstance(report_data, dict) and isinstance(report_data.get("totals"), dict):
                            totals = report_data["totals"]
                            summary["replacedCount"] = int(totals.get("replaced") or 0)
                            summary["retainedCount"] = int(totals.get("retained") or 0)
                        current["resultSummary"] = summary
                self._persist_locked()

    # --------------------------------------------------------------------- API
    def start(
        self,
        kind: str,
        runner: Callable[[Callable[[int, int, str], None], Callable[[], bool]], Any],
        *,
        context: dict[str, Any] | None = None,
        retry_of: str | None = None,
    ) -> dict[str, Any]:
        task_id = "task_" + uuid.uuid4().hex[:20]
        event = threading.Event()
        task: dict[str, Any] = {
            "taskId": task_id,
            "kind": kind,
            "projectId": (context or {}).get("projectId"),
            "retryOf": retry_of,
            "status": "queued",
            "createdAt": _now(),
            "startedAt": None,
            "finishedAt": None,
            "progress": {"completed": 0, "total": 0, "label": "已加入本机队列"},
            "result": None,
            "resultSummary": None,
            "error": None,
        }
        with self._lock:
            self._tasks[task_id] = task
            self._events[task_id] = event
            self._prune_locked()
            self._persist_locked()
            snapshot = self._snapshot_locked(task)
        try:
            self._jobs.put((task_id, event, runner))
        except Exception:
            with self._lock:
                self._tasks.pop(task_id, None)
                self._events.pop(task_id, None)
                self._persist_locked()
            raise
        return snapshot

    def get(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            task = self._tasks.get(task_id)
            return self._snapshot_locked(task) if task is not None else None

    def list(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            tasks = [
                self._snapshot_locked(task)
                for task in reversed(self._tasks.values())
                if project_id is None or task.get("projectId") == project_id
            ]
            return tasks[:30]

    def cancel(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return None
            if task["status"] in {"queued", "running"}:
                event = self._events.get(task_id)
                if event is not None:
                    event.set()
                task["status"] = "cancelling"
                task["progress"]["label"] = "已请求取消；将在当前文件处理后的检查点停止"
                self._persist_locked()
            return self._snapshot_locked(task)
