from __future__ import annotations

import json
import secrets
import threading
from contextlib import contextmanager
from urllib.parse import quote
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

from ..domain.contracts import REDACTION_MODES, SUPPORTED_FORMATS
from ..domain.errors import AppError, ConflictError, NotFoundError
from ..domain.ruleset import IMPORT_MODES, RULESET_FORMAT, rule_history_payload, rules_meta_payload
from ..vault.export import export_report
from ..vault.serialize import export_payload, project_payload, record_detail
from ..vault.store import MAX_FILE_BYTES, VaultStore
from .session import SessionGuard
from .tasks import TaskRegistry


PRODUCT_NAME = "隐文"
PRODUCT_TAGLINE = "离线文档脱敏工作台"


class ProjectCreate(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    keywords: list[str] = Field(default_factory=list, max_length=200)


class KeywordsUpdate(BaseModel):
    keywords: list[str] = Field(default_factory=list, max_length=200)


class HitStatusUpdate(BaseModel):
    accepted: bool


class HitReviewUpdate(BaseModel):
    status: str


class HitBatchReview(BaseModel):
    hitIds: list[str] = Field(max_length=5000)
    status: str


class HitReviewRestoreItem(BaseModel):
    hitId: str = Field(min_length=1, max_length=160)
    status: str


class HitReviewRestore(BaseModel):
    # Undo/redo history may need to put a low-confidence item back to suggestion.
    # This endpoint is intentionally separate from explicit human review status.
    items: list[HitReviewRestoreItem] = Field(max_length=5000)


class CategoryUpdate(BaseModel):
    categories: list[str] = Field(max_length=64)


class HitNoteUpdate(BaseModel):
    # 宽松的传输上限；业务上限 300 字符由 Store 统一校验并返回稳定错误码。
    note: str = Field(max_length=2000)


class ManualHitCreate(BaseModel):
    unitId: str = Field(min_length=1, max_length=80)
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    alias: str | None = Field(default=None, max_length=64)


class AliasUpdate(BaseModel):
    alias: str = Field(min_length=1, max_length=64)


class RestoreRequest(BaseModel):
    text: str = Field(max_length=20_000_000)
    exportId: str | None = None


class RulesUpdate(BaseModel):
    extended: bool = False
    stat_ner: bool = False
    zh_context: bool = True
    disabled_builtin: list[str] = Field(default_factory=list, max_length=20)
    custom: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    whitelist: list[dict[str, Any]] = Field(default_factory=list, max_length=200)


class RulesetExportRequest(BaseModel):
    ruleset_id: str | None = Field(default=None, max_length=64)
    version: str | None = Field(default=None, max_length=40)
    display_name: str | None = Field(default=None, max_length=80)
    description: str = Field(default="", max_length=500)


class RulesetPreviewRequest(BaseModel):
    raw: Any
    mode: str = Field(default="merge", max_length=16)


class RulesetImportRequest(BaseModel):
    raw: Any
    mode: str = Field(default="merge", max_length=16)
    expected_checksum: str | None = Field(default=None, max_length=80)
    expected_version: str | None = Field(default=None, max_length=40)


class RulesRollbackRequest(BaseModel):
    target_version: int = Field(ge=1)


class ModeUpdate(BaseModel):
    mode: str | None = None


class ExportOptionsUpdate(BaseModel):
    embeddedMediaPolicy: str = "strip"


class ExportTaskCreate(BaseModel):
    projectId: str = Field(min_length=1, max_length=100)


def _project_summary(project) -> dict[str, Any]:
    payload = project_payload(project)
    return {key: payload[key] for key in ("id", "name", "createdAt", "revision", "stats")}


def _safe_ascii_filename(name: str, fallback: str = "download") -> str:
    """Content-Disposition 的文件名兼容头，不用于本地路径。"""

    ascii_part = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"/\\;' else "_" for ch in name).strip(" .")
    return ascii_part[:120] or fallback


def create_app(
    data_dir: Path,
    *,
    static_dir: Path | None = None,
    session_token: str | None = None,
    allowed_hosts: set[str] | None = None,
) -> FastAPI:
    store = VaultStore(data_dir)
    guard = SessionGuard(session_token)
    tasks = TaskRegistry(state_path=store.runtime_dir / "tasks.json")
    app = FastAPI(title=f"{PRODUCT_NAME} 本机 API", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = store
    app.state.guard = guard
    app.state.tasks = tasks
    # 预览与定位层会并行读取同一份密文记录，并在用完后立即重新封存临时原件。
    # 同一记录的整个“物化 → 读取 → 清理”窗口串行化；不同记录仍可并行。
    preview_locks: dict[tuple[str, str], threading.Lock] = {}
    preview_locks_guard = threading.Lock()

    @contextmanager
    def preview_record_lock(project_id: str, record_id: str):
        with preview_locks_guard:
            lock = preview_locks.setdefault((project_id, record_id), threading.Lock())
        with lock:
            yield

    class LocalOnlyMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            host = request.headers.get("host", "").lower()
            if allowed_hosts is not None and host not in allowed_hosts:
                return self._json(403, "INVALID_HOST", "仅接受来自本机启动地址的请求")
            origin = request.headers.get("origin")
            if request.method in {"POST", "PUT", "PATCH", "DELETE"} and origin:
                expected = f"http://{host}"
                if allowed_hosts is not None and origin.lower() != expected:
                    return self._json(403, "INVALID_ORIGIN", "请求来源校验失败")
            path = request.url.path
            if path.startswith("/api/") and path not in {"/api/health", "/api/session"}:
                if not guard.cookie_matches(request):
                    return self._json(401, "UNAUTHORIZED", "会话已失效，请从启动器重新打开工具")
            response = await call_next(request)
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Referrer-Policy", "no-referrer")
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                "script-src 'self'; connect-src 'self'; font-src 'self' data:; object-src 'none'; "
                "base-uri 'none'; frame-ancestors 'none'",
            )
            if path.startswith("/api/") or path == "/":
                response.headers["Cache-Control"] = "no-store"
            return response

        @staticmethod
        def _json(status: int, code: str, message: str) -> JSONResponse:
            return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)

    app.add_middleware(LocalOnlyMiddleware)

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": exc.code, "message": exc.message}},
            status_code=exc.status_code,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, __: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": "VALIDATION_ERROR", "message": "输入格式不符合要求，请检查后重试"}},
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return JSONResponse({"error": {"code": "NOT_FOUND", "message": "请求的本机资源不存在"}}, status_code=404)
        if exc.status_code == 405:
            return JSONResponse({"error": {"code": "METHOD_NOT_ALLOWED", "message": "请求方法不受支持"}}, status_code=405)
        return JSONResponse(
            {"error": {"code": "HTTP_ERROR", "message": "请求处理未完成"}},
            status_code=exc.status_code if 400 <= exc.status_code <= 599 else 400,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(_: Request, __: Exception) -> JSONResponse:
        # 不把异常详情、路径或原文返回给前端；排查时只使用稳定的内部错误码。
        return JSONResponse({"error": {"code": "INTERNAL_ERROR", "message": "本机处理出现异常，未修改已有文件"}}, status_code=500)

    # ------------------------------------------------------------------ session
    @app.post("/api/session")
    async def open_session(request: Request) -> JSONResponse:
        if guard.token_matches(request.headers.get("x-session-token")):
            response = JSONResponse({"ok": True, "product": PRODUCT_NAME})
            guard.issue_cookie(response)
            return response
        if guard.cookie_matches(request):
            return JSONResponse({"ok": True, "product": PRODUCT_NAME})
        return JSONResponse(
            {"error": {"code": "UNAUTHORIZED", "message": "会话已失效，请从启动器重新打开工具"}},
            status_code=401,
        )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "product": PRODUCT_NAME, "mode": "offline", "formats": list(SUPPORTED_FORMATS), "redactionModes": list(REDACTION_MODES), "persistence": store.persistence_status()}

    # ----------------------------------------------------------------- projects
    @app.get("/api/projects")
    def list_projects() -> dict[str, Any]:
        return {"projects": [_project_summary(p) for p in reversed(list(store.projects.values()))]}

    @app.post("/api/projects", status_code=201)
    def create_project(body: ProjectCreate) -> dict[str, Any]:
        project = store.create_project(body.name, body.keywords)
        return project_payload(project)

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str) -> dict[str, Any]:
        return project_payload(store.get(project_id))

    @app.put("/api/projects/{project_id}/keywords")
    def update_keywords(project_id: str, body: KeywordsUpdate) -> dict[str, Any]:
        store.set_keywords(project_id, body.keywords)
        return project_payload(store.get(project_id))

    @app.put("/api/projects/{project_id}/rules")
    def update_rules(project_id: str, body: RulesUpdate) -> dict[str, Any]:
        store.set_rules(project_id, body.model_dump())
        return project_payload(store.get(project_id))

    @app.put("/api/projects/{project_id}/categories")
    def update_categories(project_id: str, body: CategoryUpdate) -> dict[str, Any]:
        store.set_category_selection(project_id, body.categories)
        return project_payload(store.get(project_id))

    @app.post("/api/projects/{project_id}/rules/export")
    def export_ruleset(project_id: str, body: RulesetExportRequest | None = None) -> dict[str, Any]:
        options = body or RulesetExportRequest()
        return store.export_ruleset(
            project_id, ruleset_id=options.ruleset_id, version=options.version,
            display_name=options.display_name, description=options.description,
        )

    @app.post("/api/projects/{project_id}/rules/import-preview")
    def preview_ruleset_import(project_id: str, body: RulesetPreviewRequest) -> dict[str, Any]:
        return store.preview_ruleset_import(project_id, body.raw, body.mode)

    @app.post("/api/projects/{project_id}/rules/import")
    def import_ruleset(project_id: str, body: RulesetImportRequest) -> dict[str, Any]:
        project = store.import_ruleset(
            project_id, body.raw, mode=body.mode,
            expected_checksum=body.expected_checksum, expected_version=body.expected_version,
        )
        return {
            "project": project_payload(project),
            "rulesMeta": rules_meta_payload(project),
            "history": rule_history_payload(project),
        }

    @app.get("/api/projects/{project_id}/rules/history")
    def rules_history(project_id: str) -> dict[str, Any]:
        return rule_history_payload(store.get(project_id))

    @app.post("/api/projects/{project_id}/rules/rollback")
    def rollback_rules(project_id: str, body: RulesRollbackRequest) -> dict[str, Any]:
        project = store.rollback_rules(project_id, body.target_version)
        return {
            "project": project_payload(project),
            "rulesMeta": rules_meta_payload(project),
            "history": rule_history_payload(project),
        }

    @app.put("/api/projects/{project_id}/mode")
    def update_project_mode(project_id: str, body: ModeUpdate) -> dict[str, Any]:
        store.set_project_mode(project_id, body.mode or "")
        return project_payload(store.get(project_id))

    @app.put("/api/projects/{project_id}/export-options")
    def update_export_options(project_id: str, body: ExportOptionsUpdate) -> dict[str, Any]:
        store.set_embedded_media_policy(project_id, body.embeddedMediaPolicy)
        return project_payload(store.get(project_id))

    # ------------------------------------------------------------------ records
    @app.post("/api/projects/{project_id}/records", status_code=201)
    async def import_record(
        project_id: str,
        request: Request,
        response: Response,
        file: UploadFile = File(...),
        relativePath: str | None = Form(default=None),
    ) -> dict[str, Any]:
        store.get(project_id)
        display_name = (file.filename or "file").replace("\\", "/").rsplit("/", 1)[-1]
        suffix = Path(display_name).suffix.lower().lstrip(".")
        if suffix not in SUPPORTED_FORMATS:
            raise AppError("仅支持导入 PDF、DOCX、XLSX、TXT、MD、CSV；旧格式 DOC、XLS 在本机 Office 可用时自动转换后导入", code="UNSUPPORTED_FORMAT", status_code=415)

        incoming = store.runtime_dir / project_id / ".incoming"
        incoming.mkdir(parents=True, exist_ok=True)
        temp_path = incoming / f"{secrets.token_hex(12)}.{suffix}"
        total = 0
        try:
            with temp_path.open("wb") as handle:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_FILE_BYTES:
                        raise AppError("单个文件不能超过 100 MB", code="FILE_TOO_LARGE", status_code=413)
                    handle.write(chunk)
            if total == 0:
                raise AppError("文件内容为空", code="EMPTY_FILE", status_code=400)
            result = store.add_record(
                project_id,
                temp_path=temp_path,
                original_name=display_name,
                fmt=suffix,
                relative_path=relativePath or display_name,
            )
            response.status_code = 200 if result.get("duplicate") else 201
            return {**result, "project": project_payload(store.get(project_id))}
        finally:
            await file.close()
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            try:
                incoming.rmdir()  # 只清理空目录
            except OSError:
                pass

    @app.get("/api/projects/{project_id}/records/{record_id}")
    def get_record(project_id: str, record_id: str) -> dict[str, Any]:
        project = store.get(project_id)
        record = project.records.get(record_id)
        if record is None:
            raise NotFoundError("文件记录不存在")
        return record_detail(project, record)

    @app.get("/api/projects/{project_id}/records/{record_id}/redacted")
    def get_redacted_preview(project_id: str, record_id: str) -> dict[str, Any]:
        """按当前审阅选择返回导出后的文本预览；不写回项目或导出副本。"""

        from ..vault.export import preview_redaction

        with store._lock:
            project = store.get(project_id)
            record = project.records.get(record_id)
            if record is None:
                raise NotFoundError("文件记录不存在")
            return preview_redaction(project, record)

    @app.get("/api/projects/{project_id}/review-plan")
    def get_review_plan(project_id: str) -> dict[str, Any]:
        """Server-computed v2 category counts, coverage and pre-export checklist."""
        from ..vault.review_plan import build_review_plan

        return build_review_plan(store.get(project_id))

    @app.get("/api/projects/{project_id}/records/{record_id}/preview")
    def get_record_preview(project_id: str, record_id: str, page: int = 1) -> Response:
        """Render an original-layout review frame locally; never a redacted export."""
        from ..engines.base import EngineError
        from ..engines.preview import PreviewUnsupportedError, render_preview

        with preview_record_lock(project_id, record_id):
            project = store.get(project_id)
            record = project.records.get(record_id)
            if record is None:
                raise NotFoundError("文件记录不存在")
            materialized = False
            if not record.source_path.is_file():
                materialized = store.persistence.materialize_source(project, record)
            try:
                if not materialized and not record.source_path.is_file():
                    raise EngineError("原件密文记录缺失，无法生成预览")
                preview = render_preview(record.source_path, record.format, page)
            except PreviewUnsupportedError as exc:
                raise AppError(str(exc), code="PREVIEW_FORMAT_UNSUPPORTED", status_code=415) from exc
            except ValueError as exc:
                raise AppError("预览页码超出范围", code="PREVIEW_PAGE_OUT_OF_RANGE", status_code=400) from exc
            except EngineError as exc:
                raise AppError(str(exc), code="PREVIEW_FAILED", status_code=422) from exc
            finally:
                # Preview is ephemeral: re-seal a source copy that this request decrypted.
                if materialized:
                    record.source_path.unlink(missing_ok=True)
        return Response(
            content=preview.data,
            media_type="image/png",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "X-Preview-Page": str(preview.page),
                "X-Preview-Pages": str(preview.pages),
                "X-Preview-Source-Format": preview.source_format,
            },
        )

    @app.get("/api/projects/{project_id}/records/{record_id}/preview/overlay")
    def get_record_preview_overlay(project_id: str, record_id: str, page: int = 1) -> dict[str, Any]:
        """Return local hit locator outlines for the original preview; never original values."""
        from ..engines.base import EngineError
        from ..engines.preview import PreviewHit, RASTER_PREVIEW_FORMATS, locate_preview_hits

        if page < 1:
            raise AppError("预览页码超出范围", code="PREVIEW_PAGE_OUT_OF_RANGE", status_code=400)
        project = store.get(project_id)
        record = project.records.get(record_id)
        if record is None:
            raise NotFoundError("文件记录不存在")
        fmt = record.format.lower()
        if fmt != "pdf" and fmt not in RASTER_PREVIEW_FORMATS:
            return {"page": page, "sourceFormat": fmt, "supported": False, "boxes": [], "locatedHits": 0}

        review_hits: list[PreviewHit] = []
        from ..domain.categories import category_for
        for hit in record.hits.values():
            entity = project.entities.get(hit.entity_key)
            mode = hit.mode or (entity.mode if entity else None) or project.mode_default or "alias"
            review_hits.append(
                PreviewHit(
                    hit_id=hit.id,
                    unit_id=hit.unit_id,
                    start=hit.start,
                    end=hit.end,
                    label=hit.display_label,
                    alias=entity.alias if entity else "",
                    accepted=hit.status == "accepted" and category_for(hit.label, hit.source) in project.category_selection,
                    mode=mode,
                    note=hit.note or "",
                    manual=bool(hit.manual),
                )
            )

        with preview_record_lock(project_id, record_id):
            # 锁内重新取记录，确保拿到的是本次读取时的加密源状态。
            project = store.get(project_id)
            record = project.records.get(record_id)
            if record is None:
                raise NotFoundError("文件记录不存在")
            materialized = False
            if not record.source_path.is_file():
                materialized = store.persistence.materialize_source(project, record)
            try:
                if not materialized and not record.source_path.is_file():
                    raise EngineError("原件密文记录缺失，无法定位预览命中")
                overlay = locate_preview_hits(record.source_path, fmt, page, review_hits)
            except ValueError as exc:
                raise AppError("预览页码超出范围", code="PREVIEW_PAGE_OUT_OF_RANGE", status_code=400) from exc
            except EngineError as exc:
                raise AppError(str(exc), code="PREVIEW_OVERLAY_FAILED", status_code=422) from exc
            finally:
                if materialized:
                    record.source_path.unlink(missing_ok=True)
        return {
            "page": overlay.page,
            "sourceFormat": fmt,
            "supported": overlay.supported,
            "boxes": [box.as_dict() for box in overlay.boxes],
            "locatedHits": overlay.located_hits,
        }

    # --------------------------------------------------------------------- hits
    @app.patch("/api/projects/{project_id}/hits/{hit_id}")
    def update_hit(project_id: str, hit_id: str, body: HitStatusUpdate) -> dict[str, Any]:
        store.set_hit_status(project_id, hit_id, body.accepted)
        return project_payload(store.get(project_id))

    @app.patch("/api/projects/{project_id}/hits/{hit_id}/review")
    def review_hit(project_id: str, hit_id: str, body: HitReviewUpdate) -> dict[str, Any]:
        store.set_hit_review_status(project_id, hit_id, body.status)
        return project_payload(store.get(project_id))

    @app.post("/api/projects/{project_id}/hits/review-batch")
    def review_hits(project_id: str, body: HitBatchReview) -> dict[str, Any]:
        store.review_hits(project_id, body.hitIds, body.status)
        return project_payload(store.get(project_id))

    @app.post("/api/projects/{project_id}/hits/review-restore")
    def restore_review_hits(project_id: str, body: HitReviewRestore) -> dict[str, Any]:
        store.restore_hit_review_statuses(
            project_id, [(item.hitId, item.status) for item in body.items]
        )
        return project_payload(store.get(project_id))

    @app.post("/api/projects/{project_id}/records/{record_id}/hits/manual", status_code=201)
    def add_manual_hit(project_id: str, record_id: str, body: ManualHitCreate) -> dict[str, Any]:
        store.add_manual(
            project_id,
            record_id=record_id,
            unit_id=body.unitId,
            start=body.start,
            end=body.end,
            alias=body.alias or None,
        )
        return record_detail(store.get(project_id), store.get(project_id).records[record_id])

    # ----------------------------------------------------------------- entities
    @app.put("/api/projects/{project_id}/entities/{entity_id}/alias")
    def update_alias(project_id: str, entity_id: str, body: AliasUpdate) -> dict[str, Any]:
        store.update_alias(project_id, entity_id, body.alias)
        return project_payload(store.get(project_id))

    @app.put("/api/projects/{project_id}/entities/{entity_id}/mode")
    def update_entity_mode(project_id: str, entity_id: str, body: ModeUpdate) -> dict[str, Any]:
        store.update_entity_mode(project_id, entity_id, body.mode)
        return project_payload(store.get(project_id))

    @app.patch("/api/projects/{project_id}/hits/{hit_id}/mode")
    def update_hit_mode(project_id: str, hit_id: str, body: ModeUpdate) -> dict[str, Any]:
        store.update_hit_mode(project_id, hit_id, body.mode)
        return record_detail(store.get(project_id), store._find_hit(store.get(project_id), hit_id)[0])

    @app.patch("/api/projects/{project_id}/hits/{hit_id}/note")
    def update_hit_note(project_id: str, hit_id: str, body: HitNoteUpdate) -> dict[str, Any]:
        store.set_hit_note(project_id, hit_id, body.note)
        project = store.get(project_id)
        return record_detail(project, store._find_hit(project, hit_id)[0])

    # ------------------------------------------------ export / mapping / restore
    @app.post("/api/projects/{project_id}/exports", status_code=201)
    def export_project(project_id: str) -> dict[str, Any]:
        project = store.get(project_id)
        result = store.export(project_id)
        return {**result, "project": project_payload(project)}

    def _enqueue_export(project_id: str, retry_of: str | None = None) -> dict[str, Any]:
        store.get(project_id)  # 在入队前校验项目与会话范围。

        def run_export(progress, cancel) -> dict[str, Any]:
            result = store.export(project_id, progress=progress, cancel=cancel)
            return {**result, "project": project_payload(store.get(project_id))}

        return tasks.start("export", run_export, context={"projectId": project_id}, retry_of=retry_of)

    # 本机后台导出任务：单工作线程 FIFO；元数据可恢复，取消为协作式且不中断单文件引擎调用。
    @app.post("/api/tasks/exports", status_code=202)
    def create_export_task(body: ExportTaskCreate) -> dict[str, Any]:
        return _enqueue_export(body.projectId)

    @app.get("/api/tasks/{task_id}")
    def get_task(task_id: str) -> dict[str, Any]:
        task = tasks.get(task_id)
        if task is None:
            raise NotFoundError("本机任务不存在或已过期")
        return task

    @app.get("/api/tasks")
    def list_tasks(projectId: str | None = None) -> dict[str, Any]:
        return {"tasks": tasks.list(projectId)}

    @app.post("/api/tasks/{task_id}/retry", status_code=202)
    def retry_task(task_id: str) -> dict[str, Any]:
        original = tasks.get(task_id)
        if original is None:
            raise NotFoundError("本机任务不存在或已过期")
        if original.get("kind") != "export" or original.get("status") not in {"interrupted", "failed", "cancelled"}:
            raise ConflictError("仅中断、失败或已取消的导出任务可按需重试", code="TASK_NOT_RETRYABLE", status_code=409)
        project_id = original.get("projectId")
        if not isinstance(project_id, str) or not project_id:
            raise ConflictError("任务缺少可重试的项目范围", code="TASK_NOT_RETRYABLE", status_code=409)
        return _enqueue_export(project_id, retry_of=task_id)

    @app.post("/api/tasks/{task_id}/cancel")
    def cancel_task(task_id: str) -> dict[str, Any]:
        task = tasks.cancel(task_id)
        if task is None:
            raise NotFoundError("本机任务不存在或已过期")
        return task

    @app.get("/api/projects/{project_id}/exports/{export_id}/report")
    def get_export_report(project_id: str, export_id: str) -> dict[str, Any]:
        _, export = _export(project_id, export_id)
        report = export_report(export)
        if report is None:
            raise NotFoundError("该历史导出没有可读摘要，请重新生成脱敏副本")
        return report

    def _export(project_id: str, export_id: str):
        project = store.get(project_id)
        export = project.exports.get(export_id)
        if export is None:
            raise NotFoundError("导出记录不存在")
        return project, export

    @app.get("/api/projects/{project_id}/exports/{export_id}/mapping")
    def download_mapping(project_id: str, export_id: str) -> Response:
        _, export = _export(project_id, export_id)
        if not export.mapping_path.exists():
            raise NotFoundError("映射文件不存在")
        payload = json.loads(export.mapping_path.read_text(encoding="utf-8"))
        return JSONResponse(
            payload,
            headers={
                "Content-Disposition": f'attachment; filename="alias-map-{export_id}.json"',
                "Cache-Control": "no-store",
            },
        )

    @app.get("/api/projects/{project_id}/exports/{export_id}/files/{record_id}")
    def download_redacted(project_id: str, export_id: str, record_id: str) -> Response:
        _, export = _export(project_id, export_id)
        exported = next((item for item in export.files if item.record_id == record_id), None)
        if exported is None or not exported.stored_path.is_file():
            raise NotFoundError("导出文件不存在")
        media_types = {
            "pdf": "application/pdf",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "txt": "text/plain; charset=utf-8",
            "md": "text/markdown; charset=utf-8",
            "csv": "text/csv; charset=utf-8",
        }
        return FileResponse(
            exported.stored_path,
            media_type=media_types.get(exported.format, "application/octet-stream"),
            filename=exported.name,
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/projects/{project_id}/restore")
    def restore(project_id: str, body: RestoreRequest) -> dict[str, Any]:
        return store.restore(project_id, body.text, export_id=body.exportId)

    @app.post("/api/projects/{project_id}/restore-file")
    async def restore_file_endpoint(
        project_id: str,
        file: UploadFile = File(...),
        recordId: str = Form(...),
        exportId: str | None = Form(default=None),
    ) -> Response:
        from ..vault.restore_files import restore_file

        project = store.get(project_id)
        suffix = Path(file.filename or "restored.txt").suffix.lower().lstrip(".")
        if suffix not in {"txt", "md", "csv", "docx", "xlsx", "pptx"}:
            raise AppError("文件级还原仅支持 TXT、MD、CSV、DOCX、XLSX、PPTX", code="RESTORE_FORMAT_UNSUPPORTED", status_code=415)
        incoming = store.runtime_dir / project_id / ".incoming-restore"
        incoming.mkdir(parents=True, exist_ok=True)
        temp_path = incoming / f"{secrets.token_hex(12)}.{suffix}"
        total = 0
        try:
            with temp_path.open("wb") as handle:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_FILE_BYTES:
                        raise AppError("还原上传文件超过 100 MB", code="FILE_TOO_LARGE", status_code=413)
                    handle.write(chunk)
            if total == 0:
                raise AppError("上传的脱敏文件为空", code="EMPTY_FILE", status_code=400)
            with store._lock:
                result = restore_file(project, export_id=exportId, record_id=recordId, redacted_path=temp_path, fmt=suffix)
                store._audit(
                    "file.restored", projectId=project_id, exportId=exportId, recordId=recordId,
                    format=suffix, bytes=len(result.get("data", b"")), replaced=result.get("replaced", 0),
                )
        finally:
            await file.close()
            temp_path.unlink(missing_ok=True)
            try:
                incoming.rmdir()
            except OSError:
                pass
        media = {
            "txt": "text/plain; charset=utf-8", "md": "text/markdown; charset=utf-8", "csv": "text/csv; charset=utf-8",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        }[suffix]
        return Response(
            content=result.pop("data"), media_type=media,
            headers={
                "Content-Disposition": f"attachment; filename=restored.{suffix}; filename*=UTF-8''{quote(result['filename'])}",
                "X-Restore-Replaced": str(result["replaced"]),
                "X-Restore-Used-Aliases": str(result["usedAliases"]),
                "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            },
        )

    # ------------------------------------------------------------------- static
    if static_dir is not None:
        static_dir = Path(static_dir).resolve()
        assets = static_dir / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        @app.get("/")
        def index() -> Response:
            page = static_dir / "index.html"
            if not page.is_file():
                return JSONResponse(
                    {"error": {"code": "UI_NOT_BUILT", "message": "界面尚未构建，请运行一键启动脚本"}},
                    status_code=503,
                )
            return FileResponse(page, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})

    return app
