import type {
  ApiErrorBody,
  ExportTaskSnapshot,
  ExportResult,
  ExportReport,
  Hit,
  ImportResult,
  PreviewOverlay,
  Project,
  ProjectSummary,
  RedactionPreview,
  RecordDetail,
  RedactionMode,
  RestoreResult,
  RulesConfig,
  RuleHistory,
  RuleMutationResult,
  RulesetExportOptions,
  RulesetImportPreview,
  RulesetPayload,
  ReviewPlan,
  ReviewStatus,
} from "./types";

export class ApiError extends Error {
  code: string;
  status: number;

  constructor(message: string, code = "REQUEST_FAILED", status = 0) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

let startupToken: string | null = null;

function readStartupToken(): string | null {
  const raw = window.location.hash.replace(/^#/, "");
  if (!raw) return null;
  const params = new URLSearchParams(raw);
  return params.get("token");
}

async function parseError(response: Response): Promise<ApiError> {
  let code = "REQUEST_FAILED";
  let message = "操作未完成，请稍后重试";
  try {
    const data = (await response.json()) as ApiErrorBody;
    if (data.error?.message) message = data.error.message;
    if (data.error?.code) code = data.error.code;
  } catch {
    // 保留通用错误信息，不读取或回显响应正文。
  }
  return new ApiError(message, code, response.status);
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  let response: Response;
  try {
    response = await fetch(path, { ...init, headers, credentials: "same-origin", cache: "no-store" });
  } catch {
    throw new ApiError("本机服务未响应，请确认启动窗口仍在运行", "LOCAL_SERVICE_UNAVAILABLE");
  }
  if (!response.ok) throw await parseError(response);
  return (await response.json()) as T;
}

/** 用启动器 URL fragment 中的短时令牌换取 HttpOnly 会话；令牌不写入磁盘或日志。 */
export async function establishSession(): Promise<void> {
  startupToken = readStartupToken();
  if (window.location.hash) {
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }
  const headers: Record<string, string> = {};
  if (startupToken) headers["X-Session-Token"] = startupToken;
  try {
    await request<{ ok: boolean }>("/api/session", { method: "POST", headers });
  } finally {
    startupToken = null;
  }
}

export const listProjects = () => request<{ projects: ProjectSummary[] }>("/api/projects");

export const createProject = (name: string | undefined, keywords: string[] = []) =>
  request<Project>("/api/projects", {
    method: "POST",
    body: JSON.stringify({ name: name || null, keywords }),
  });

export const getProject = (projectId: string) =>
  request<Project>(`/api/projects/${encodeURIComponent(projectId)}`);

/** v2 review plan: server-computed categories, counts, coverage and gate. */
export const getReviewPlan = (projectId: string) =>
  request<ReviewPlan>(`/api/projects/${encodeURIComponent(projectId)}/review-plan`);

export const updateCategories = (projectId: string, categories: string[]) =>
  request<Project>(`/api/projects/${encodeURIComponent(projectId)}/categories`, {
    method: "PUT",
    body: JSON.stringify({ categories }),
  });

export const reviewHit = (projectId: string, hitId: string, status: ReviewStatus) =>
  request<Project>(`/api/projects/${encodeURIComponent(projectId)}/hits/${encodeURIComponent(hitId)}/review`, {
    method: "PATCH",
    body: JSON.stringify({ status }),
  });

export const submitReviewBatch = (projectId: string, hitIds: string[], status: "accepted" | "rejected") =>
  request<Project>(`/api/projects/${encodeURIComponent(projectId)}/hits/review-batch`, {
    method: "POST",
    body: JSON.stringify({ hitIds, status }),
  });

/** Internal undo/redo transport: only used to replay decisions made in this view. */
export const restoreHitReviews = (
  projectId: string,
  items: { hitId: string; status: ReviewStatus }[],
) =>
  request<Project>(`/api/projects/${encodeURIComponent(projectId)}/hits/review-restore`, {
    method: "POST",
    body: JSON.stringify({ items }),
  });

export const getExportReport = (projectId: string, exportId: string) =>
  request<ExportReport>(
    `/api/projects/${encodeURIComponent(projectId)}/exports/${encodeURIComponent(exportId)}/report`,
  );

export const updateKeywords = (projectId: string, keywords: string[]) =>
  request<Project>(`/api/projects/${encodeURIComponent(projectId)}/keywords`, {
    method: "PUT",
    body: JSON.stringify({ keywords }),
  });

export const getRecord = (projectId: string, recordId: string) =>
  request<RecordDetail>(
    `/api/projects/${encodeURIComponent(projectId)}/records/${encodeURIComponent(recordId)}`,
  );

export async function getRecordPreview(
  projectId: string,
  recordId: string,
  page = 1,
  signal?: AbortSignal,
): Promise<{ blob: Blob; page: number; pages: number; format: string }> {
  let response: Response;
  try {
    response = await fetch(
      `/api/projects/${encodeURIComponent(projectId)}/records/${encodeURIComponent(recordId)}/preview?page=${page}`,
      { credentials: "same-origin", cache: "no-store", signal },
    );
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError("本机服务未响应，请确认启动窗口仍在运行", "LOCAL_SERVICE_UNAVAILABLE");
  }
  if (!response.ok) throw await parseError(response);
  const blob = await response.blob();
  if (blob.type !== "image/png") {
    throw new ApiError("本机返回的预览格式无效", "PREVIEW_INVALID");
  }
  return {
    blob,
    page: Number(response.headers.get("X-Preview-Page") || page),
    pages: Math.max(1, Number(response.headers.get("X-Preview-Pages") || 1)),
    format: response.headers.get("X-Preview-Source-Format") || "",
  };
}

export async function getRecordPreviewOverlay(
  projectId: string,
  recordId: string,
  page = 1,
  signal?: AbortSignal,
): Promise<PreviewOverlay> {
  let response: Response;
  try {
    response = await fetch(
      `/api/projects/${encodeURIComponent(projectId)}/records/${encodeURIComponent(recordId)}/preview/overlay?page=${page}`,
      { credentials: "same-origin", cache: "no-store", signal },
    );
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError("本机服务未响应，请确认启动窗口仍在运行", "LOCAL_SERVICE_UNAVAILABLE");
  }
  if (!response.ok) throw await parseError(response);
  const data = (await response.json()) as PreviewOverlay;
  return {
    ...data,
    page: Number(data.page || page),
    boxes: Array.isArray(data.boxes) ? data.boxes : [],
    locatedHits: Math.max(0, Number(data.locatedHits || 0)),
    supported: Boolean(data.supported),
  };
}

export const setHitAccepted = (projectId: string, hitId: string, accepted: boolean) =>
  request<Project>(`/api/projects/${encodeURIComponent(projectId)}/hits/${encodeURIComponent(hitId)}`, {
    method: "PATCH",
    body: JSON.stringify({ accepted }),
  });

export const setHitNote = (projectId: string, hitId: string, note: string) =>
  request<RecordDetail>(
    `/api/projects/${encodeURIComponent(projectId)}/hits/${encodeURIComponent(hitId)}/note`,
    { method: "PATCH", body: JSON.stringify({ note }) },
  );

export const addManualHit = (
  projectId: string,
  recordId: string,
  draft: { unitId: string; start: number; end: number; alias?: string },
) =>
  request<RecordDetail>(
    `/api/projects/${encodeURIComponent(projectId)}/records/${encodeURIComponent(recordId)}/hits/manual`,
    { method: "POST", body: JSON.stringify(draft) },
  );

export const updateEntityAlias = (projectId: string, entityId: string, alias: string) =>
  request<Project>(
    `/api/projects/${encodeURIComponent(projectId)}/entities/${encodeURIComponent(entityId)}/alias`,
    { method: "PUT", body: JSON.stringify({ alias }) },
  );

export const exportProject = (projectId: string) =>
  request<ExportResult>(`/api/projects/${encodeURIComponent(projectId)}/exports`, { method: "POST" });

export const startExportTask = (projectId: string) =>
  request<ExportTaskSnapshot>("/api/tasks/exports", {
    method: "POST",
    body: JSON.stringify({ projectId }),
  });

export const getExportTask = (taskId: string) =>
  request<ExportTaskSnapshot>(`/api/tasks/${encodeURIComponent(taskId)}`);

export const cancelExportTask = (taskId: string) =>
  request<ExportTaskSnapshot>(`/api/tasks/${encodeURIComponent(taskId)}/cancel`, { method: "POST" });

export const listExportTasks = (projectId?: string) =>
  request<{ tasks: ExportTaskSnapshot[] }>(
    `/api/tasks${projectId ? `?projectId=${encodeURIComponent(projectId)}` : ""}`,
  );

export const retryExportTask = (taskId: string) =>
  request<ExportTaskSnapshot>(`/api/tasks/${encodeURIComponent(taskId)}/retry`, { method: "POST" });

export const getRecordRedactedPreview = (projectId: string, recordId: string) =>
  request<RedactionPreview>(
    `/api/projects/${encodeURIComponent(projectId)}/records/${encodeURIComponent(recordId)}/redacted`,
  );

export const restoreText = (projectId: string, text: string, exportId?: string) =>
  request<RestoreResult>(`/api/projects/${encodeURIComponent(projectId)}/restore`, {
    method: "POST",
    body: JSON.stringify({ text, exportId: exportId || null }),
  });

export const updateRules = (projectId: string, rules: RulesConfig) =>
  request<Project>(`/api/projects/${encodeURIComponent(projectId)}/rules`, {
    method: "PUT",
    body: JSON.stringify(rules),
  });

export const exportRuleset = (projectId: string, options: RulesetExportOptions = {}) =>
  request<RulesetPayload>(`/api/projects/${encodeURIComponent(projectId)}/rules/export`, {
    method: "POST",
    body: JSON.stringify({
      ruleset_id: options.rulesetId || null,
      version: options.version || null,
      display_name: options.displayName || null,
      description: options.description || "",
    }),
  });

export const previewRulesetImport = (projectId: string, raw: unknown, mode: "merge" | "replace") =>
  request<RulesetImportPreview>(`/api/projects/${encodeURIComponent(projectId)}/rules/import-preview`, {
    method: "POST",
    body: JSON.stringify({ raw, mode }),
  });

export const importRuleset = (
  projectId: string,
  raw: unknown,
  mode: "merge" | "replace",
  expectedChecksum?: string,
  expectedVersion?: string,
) =>
  request<RuleMutationResult>(`/api/projects/${encodeURIComponent(projectId)}/rules/import`, {
    method: "POST",
    body: JSON.stringify({
      raw,
      mode,
      expected_checksum: expectedChecksum || null,
      expected_version: expectedVersion || null,
    }),
  });

export const getRulesHistory = (projectId: string) =>
  request<RuleHistory>(`/api/projects/${encodeURIComponent(projectId)}/rules/history`);

export const rollbackRules = (projectId: string, targetVersion: number) =>
  request<RuleMutationResult>(`/api/projects/${encodeURIComponent(projectId)}/rules/rollback`, {
    method: "POST",
    body: JSON.stringify({ target_version: targetVersion }),
  });

export const updateProjectMode = (projectId: string, mode: RedactionMode) =>
  request<Project>(`/api/projects/${encodeURIComponent(projectId)}/mode`, {
    method: "PUT",
    body: JSON.stringify({ mode }),
  });

export const updateExportOptions = (projectId: string, embeddedMediaPolicy: "strip" | "redact") =>
  request<Project>(`/api/projects/${encodeURIComponent(projectId)}/export-options`, {
    method: "PUT",
    body: JSON.stringify({ embeddedMediaPolicy }),
  });

export const updateEntityMode = (projectId: string, entityId: string, mode: RedactionMode | null) =>
  request<Project>(`/api/projects/${encodeURIComponent(projectId)}/entities/${encodeURIComponent(entityId)}/mode`, {
    method: "PUT",
    body: JSON.stringify({ mode }),
  });

export const updateHitMode = (projectId: string, hitId: string, mode: RedactionMode | null) =>
  request<RecordDetail>(`/api/projects/${encodeURIComponent(projectId)}/hits/${encodeURIComponent(hitId)}/mode`, {
    method: "PATCH",
    body: JSON.stringify({ mode }),
  });

export async function restoreLocalFile(
  projectId: string,
  file: File,
  recordId: string,
  exportId?: string,
): Promise<{ blob: Blob; replaced: number; usedAliases: number }> {
  const form = new FormData();
  form.append("file", file, file.name);
  form.append("recordId", recordId);
  if (exportId) form.append("exportId", exportId);
  let response: Response;
  try {
    response = await fetch(`/api/projects/${encodeURIComponent(projectId)}/restore-file`, {
      method: "POST", body: form, credentials: "same-origin", cache: "no-store",
    });
  } catch {
    throw new ApiError("本机服务未响应，请确认启动窗口仍在运行", "LOCAL_SERVICE_UNAVAILABLE");
  }
  if (!response.ok) throw await parseError(response);
  return {
    blob: await response.blob(),
    replaced: Number(response.headers.get("X-Restore-Replaced") || 0),
    usedAliases: Number(response.headers.get("X-Restore-Used-Aliases") || 0),
  };
}

export function uploadRecord(
  projectId: string,
  file: File,
  relativePath: string,
  handlers: {
    onProgress?: (fraction: number) => void;
    signal?: AbortSignal;
  } = {},
): Promise<ImportResult> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/projects/${encodeURIComponent(projectId)}/records`);
    xhr.withCredentials = true;
    xhr.responseType = "json";
    xhr.timeout = 180_000;

    const onAbort = () => xhr.abort();
    if (handlers.signal?.aborted) {
      reject(new ApiError("已取消导入", "CANCELLED"));
      return;
    }
    handlers.signal?.addEventListener("abort", onAbort, { once: true });

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        handlers.onProgress?.(Math.min(0.92, event.loaded / event.total));
      }
    };
    xhr.onload = () => {
      handlers.signal?.removeEventListener("abort", onAbort);
      if (xhr.status === 200 || xhr.status === 201) {
        handlers.onProgress?.(1);
        resolve(xhr.response as ImportResult);
        return;
      }
      const body = xhr.response as ApiErrorBody | null;
      reject(
        new ApiError(
          body?.error?.message || "文件导入未完成",
          body?.error?.code || `HTTP_${xhr.status}`,
          xhr.status,
        ),
      );
    };
    xhr.onerror = () => {
      handlers.signal?.removeEventListener("abort", onAbort);
      reject(new ApiError("上传时本机服务连接中断", "LOCAL_SERVICE_UNAVAILABLE"));
    };
    xhr.ontimeout = () => {
      handlers.signal?.removeEventListener("abort", onAbort);
      reject(new ApiError("文件处理超时，请拆分为较小的文件后重试", "TIMEOUT"));
    };
    xhr.onabort = () => {
      handlers.signal?.removeEventListener("abort", onAbort);
      reject(new ApiError("已取消导入", "CANCELLED"));
    };

    const form = new FormData();
    form.append("file", file, file.name);
    form.append("relativePath", relativePath);
    xhr.send(form);
  });
}
