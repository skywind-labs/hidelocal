import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { ApiError, restoreText } from "../api";
import type { ExportResult, ExportSummary, ExportTaskSnapshot, Project, RestoreResult, SupportedFormat } from "../types";
import { formatBytes, formatClock, formatLongDate } from "../format";
import {
  MAX_BATCH_ITEMS,
  MAX_RESTORE_CHARS,
  TEXT_FILE_ACCEPT,
  decodeLocalTextFile,
  formatRestoreChars,
  isSupportedTextFile,
  restoredDownloadName,
} from "../restoreBatch";
import { Icon, type IconName } from "./Icons";
import { FileRestorePanel } from "./FileRestorePanel";

interface HandoffWorkspaceProps {
  project: Project;
  exporting: boolean;
  exportTask?: ExportTaskSnapshot | null;
  exportTasks?: ExportTaskSnapshot[];
  onCancelExport?: () => void;
  onExport: () => Promise<ExportResult | null>;
  onEmbeddedMediaPolicyChange?: (policy: "strip" | "redact") => Promise<void>;
  onRetryExport?: (taskId: string) => Promise<ExportResult | null>;
  onGoReview: () => void;
}

const FORMAT_ICON: Record<SupportedFormat, IconName> = {
  pdf: "filePdf",
  docx: "fileDoc",
  xlsx: "fileSheet",
  txt: "file",
  md: "file",
  csv: "fileSheet",
  png: "image",
  jpg: "image",
  jpeg: "image",
  bmp: "image",
  tif: "image",
  tiff: "image",
  webp: "image",
  gif: "image",
};

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "本地服务暂时没有响应，请稍后重试";
}

type BatchItemStatus = "pending" | "restoring" | "done" | "error";

interface RestoreBatchItem {
  id: string;
  name: string;
  source: "paste" | "file";
  chars: number;
  size?: number;
  encoding?: string;
  downloadName: string;
  /** 成功后释放输入字符串，只保留本机返回的还原结果。 */
  input?: string;
  status: BatchItemStatus;
  result?: RestoreResult;
  error?: string;
}

const BATCH_STATUS_LABEL: Record<BatchItemStatus, string> = {
  pending: "待还原",
  restoring: "还原中",
  done: "已还原",
  error: "未完成",
};

const TASK_STATUS_LABEL: Record<ExportTaskSnapshot["status"], string> = {
  queued: "排队中",
  running: "生成中",
  cancelling: "等待安全检查点",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
  interrupted: "上次运行中断",
};

export function HandoffWorkspace({ project, exporting, exportTask, exportTasks = [], onCancelExport, onExport, onRetryExport, onGoReview, onEmbeddedMediaPolicyChange }: HandoffWorkspaceProps) {
  const [selectedExportId, setSelectedExportId] = useState<string>(project.lastExportId ?? "");
  const [input, setInput] = useState("");
  const [restoring, setRestoring] = useState(false);
  const [restoreError, setRestoreError] = useState("");
  const [result, setResult] = useState<RestoreResult | null>(null);
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState("");
  const [batchItems, setBatchItems] = useState<RestoreBatchItem[]>([]);
  const [batchNotice, setBatchNotice] = useState("");
  const [batchCopyError, setBatchCopyError] = useState("");
  const [batchCopiedId, setBatchCopiedId] = useState("");
  const [viewedBatchId, setViewedBatchId] = useState("");
  const [batchImporting, setBatchImporting] = useState(false);
  const [batchRunning, setBatchRunning] = useState(false);
  const [batchProgress, setBatchProgress] = useState<{ finished: number; total: number } | null>(null);
  const [activeBatchName, setActiveBatchName] = useState("");
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const itemSeqRef = useRef(0);
  const pasteSeqRef = useRef(0);
  const batchRunRef = useRef(0);

  useEffect(() => {
    batchRunRef.current += 1;
    setSelectedExportId(project.lastExportId ?? "");
    setInput("");
    setRestoring(false);
    setRestoreError("");
    setResult(null);
    setCopied(false);
    setCopyError("");
    setBatchItems([]);
    setBatchNotice("");
    setBatchCopyError("");
    setBatchCopiedId("");
    setViewedBatchId("");
    setBatchImporting(false);
    setBatchRunning(false);
    setBatchProgress(null);
    setActiveBatchName("");
    pasteSeqRef.current = 0;
  }, [project.id]);

  useEffect(() => {
    if (project.lastExportId) setSelectedExportId(project.lastExportId);
  }, [project.lastExportId]);

  const latestExport: ExportSummary | null = useMemo(() => {
    if (project.exports.length === 0) return null;
    return (
      project.exports.find((item) => item.exportId === project.lastExportId) ??
      project.exports[project.exports.length - 1]
    );
  }, [project.exports, project.lastExportId]);

  const selectedExport = project.exports.find((item) => item.exportId === selectedExportId) ?? null;
  const latestReport = latestExport?.report ?? null;
  const activeEntities = project.entities.filter((entity) => entity.acceptedCount > 0).length;
  const embeddedMediaPolicy = project.embeddedMediaPolicy ?? "strip";
  const restoreBusy = restoring || batchRunning || batchImporting;
  const actionableBatchCount = batchItems.filter((item) => item.input !== undefined).length;
  const completedBatchCount = batchItems.filter((item) => item.status === "done").length;
  const failedBatchCount = batchItems.filter((item) => item.status === "error").length;
  const viewedBatchItem = batchItems.find((item) => item.id === viewedBatchId && item.result) ?? null;

  const nextBatchId = () => {
    itemSeqRef.current += 1;
    return `restore-batch-${itemSeqRef.current}`;
  };

  const handleGenerate = async () => {
    const created = await onExport();
    if (created) {
      setSelectedExportId(created.exportId);
      setRestoreError("");
    }
  };

  const handleRetry = async (taskId: string) => {
    if (!onRetryExport) return;
    const created = await onRetryExport(taskId);
    if (created) setSelectedExportId(created.exportId);
  };

  const handleRestore = async () => {
    if (restoreBusy) return;
    const text = input;
    if (!text.trim()) {
      setRestoreError("请先粘贴需要还原的文本");
      return;
    }
    if (!selectedExportId) {
      setRestoreError("请先生成一次脱敏导出，再还原文本");
      return;
    }
    setRestoring(true);
    setRestoreError("");
    setCopyError("");
    setCopied(false);
    try {
      const restored = await restoreText(project.id, text, selectedExportId);
      setResult(restored);
    } catch (error) {
      setRestoreError(errorMessage(error));
    } finally {
      setRestoring(false);
    }
  };

  const rememberCopied = (slot: "single" | "batch", itemId = "") => {
    if (slot === "single") {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2200);
      return;
    }
    setBatchCopiedId(itemId);
    window.setTimeout(() => setBatchCopiedId((current) => (current === itemId ? "" : current)), 2200);
  };

  const copyRestoredText = async (text: string, slot: "single" | "batch", itemId = "") => {
    if (slot === "single") {
      setCopyError("");
      try {
        await navigator.clipboard.writeText(text);
        rememberCopied("single");
      } catch {
        setCopyError("未能自动复制，请在结果框中手动选中文本复制。");
      }
      return;
    }
    setBatchCopyError("");
    try {
      await navigator.clipboard.writeText(text);
      rememberCopied("batch", itemId);
    } catch {
      const item = batchItems.find((candidate) => candidate.id === itemId);
      setBatchCopyError(`未能自动复制${item ? `「${item.name}」` : "该结果"}，请打开结果预览后手动选中复制。`);
    }
  };

  const downloadRestoredText = (text: string, fileName: string) => {
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = fileName;
    link.style.display = "none";
    document.body.appendChild(link);
    try {
      link.click();
    } finally {
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  };

  const handleAddPasteToBatch = () => {
    if (restoreBusy) return;
    if (!input.trim()) {
      setRestoreError("请先粘贴需要批量还原的文本");
      return;
    }
    if (input.length > MAX_RESTORE_CHARS) {
      setRestoreError(`单段文本超过 ${MAX_RESTORE_CHARS.toLocaleString("zh-CN")} 字符上限，请拆分后再添加`);
      return;
    }
    if (batchItems.length >= MAX_BATCH_ITEMS) {
      setRestoreError(`单批最多 ${MAX_BATCH_ITEMS} 项，请先移除已完成项或清空队列`);
      return;
    }
    pasteSeqRef.current += 1;
    const sequence = pasteSeqRef.current;
    const name = `粘贴文本 ${sequence}`;
    const item: RestoreBatchItem = {
      id: nextBatchId(),
      name,
      source: "paste",
      chars: input.length,
      downloadName: restoredDownloadName(`粘贴文本-${sequence}`, `粘贴文本-${sequence}`),
      input,
      status: "pending",
    };
    setBatchItems((current) => [...current, item]);
    setBatchNotice("");
    setRestoreError("");
    setInput("");
    setResult(null);
    setCopied(false);
    setCopyError("");
  };

  const handleTextFilesSelected = async (event: ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (picked.length === 0 || restoreBusy) return;

    const runId = batchRunRef.current;
    const room = Math.max(0, MAX_BATCH_ITEMS - batchItems.length);
    const acceptedForRead = picked.slice(0, room);
    const skipped = picked.length - acceptedForRead.length;
    setBatchNotice("");
    setBatchCopyError("");
    setRestoreError("");
    setBatchImporting(true);
    const prepared: RestoreBatchItem[] = [];
    try {
      for (let index = 0; index < acceptedForRead.length; index += 1) {
        const file = acceptedForRead[index];
        const sequence = itemSeqRef.current + 1;
        const fallbackBase = `本地文本-${sequence}`;
        const stem = file.name.replace(/\.[^.]+$/, "") || fallbackBase;
        const common = {
          id: `restore-batch-${sequence}`,
          name: file.name,
          source: "file" as const,
          size: file.size,
          downloadName: restoredDownloadName(stem, fallbackBase),
        };
        itemSeqRef.current = sequence;
        if (!isSupportedTextFile(file)) {
          prepared.push({
            ...common,
            chars: 0,
            status: "error",
            error: "不是支持的本地文本类型，已跳过。",
          });
          continue;
        }
        try {
          const decoded = await decodeLocalTextFile(file);
          prepared.push({
            ...common,
            chars: decoded.text.length,
            encoding: decoded.encoding,
            status: "pending",
            input: decoded.text,
          });
        } catch (error) {
          prepared.push({
            ...common,
            chars: 0,
            status: "error",
            error: error instanceof Error ? error.message : "读取本地文本失败。",
          });
        }
      }
      if (runId !== batchRunRef.current) return;
      setBatchItems((current) => [...current, ...prepared]);
      if (skipped > 0) {
        setBatchNotice(`单批最多 ${MAX_BATCH_ITEMS} 项，本次有 ${skipped} 个文件未加入队列。`);
      }
    } finally {
      if (runId === batchRunRef.current) setBatchImporting(false);
    }
  };

  const handleBatchRestore = async () => {
    if (restoreBusy) return;
    if (!selectedExportId || !selectedExport) {
      setBatchNotice("请先生成一次脱敏导出，再批量还原文本。");
      return;
    }
    const queued = batchItems.filter((item) => item.input !== undefined);
    if (queued.length === 0) return;
    const projectId = project.id;
    const exportId = selectedExportId;
    const runId = batchRunRef.current + 1;
    batchRunRef.current = runId;
    let succeeded = 0;
    let failed = 0;
    setBatchRunning(true);
    setBatchNotice("");
    setBatchCopyError("");
    setBatchCopiedId("");
    setViewedBatchId("");
    setBatchProgress({ finished: 0, total: queued.length });
    try {
      for (const candidate of queued) {
        if (runId !== batchRunRef.current) return;
        const text = candidate.input;
        if (text === undefined) continue;
        setActiveBatchName(candidate.name);
        setBatchItems((current) =>
          current.map((item) =>
            item.id === candidate.id
              ? { ...item, status: "restoring", error: undefined, result: undefined }
              : item,
          ),
        );
        try {
          const restored = await restoreText(projectId, text, exportId);
          if (runId !== batchRunRef.current) return;
          succeeded += 1;
          setBatchItems((current) =>
            current.map((item) =>
              item.id === candidate.id
                ? { ...item, status: "done", result: restored, error: undefined, input: undefined }
                : item,
            ),
          );
        } catch (error) {
          if (runId !== batchRunRef.current) return;
          failed += 1;
          const message = errorMessage(error);
          setBatchItems((current) =>
            current.map((item) =>
              item.id === candidate.id ? { ...item, status: "error", error: message } : item,
            ),
          );
        }
        setBatchProgress({ finished: succeeded + failed, total: queued.length });
      }
      if (runId !== batchRunRef.current) return;
      setActiveBatchName("");
      setBatchNotice(
        failed > 0
          ? `批量还原结束：${succeeded} 项成功，${failed} 项未完成，可修正后重试未完成项。`
          : `批量还原完成：${succeeded} 项均已在当前设备还原。`,
      );
    } finally {
      if (runId === batchRunRef.current) {
        setBatchRunning(false);
        setBatchProgress(null);
        setActiveBatchName("");
      }
    }
  };

  // 只取消尚未完成的本地批量还原：已完成结果保留，进行中的条目回到待还原，
  // 已在途的回包因 runId 变化被丢弃，循环在下一个检查点停止。
  const handleBatchCancel = () => {
    if (!batchRunning) return;
    batchRunRef.current += 1;
    setBatchRunning(false);
    setBatchProgress(null);
    setActiveBatchName("");
    setBatchItems((current) =>
      current.map((item) =>
        item.status === "restoring" ? { ...item, status: "pending", result: undefined, error: undefined } : item,
      ),
    );
    setBatchNotice("已取消批量还原：已完成的结果保留，未完成项仍留在队列中，可稍后重新运行。");
  };

  const handleRemoveBatchItem = (itemId: string) => {
    if (restoreBusy) return;
    setBatchItems((current) => current.filter((item) => item.id !== itemId));
    setViewedBatchId((current) => (current === itemId ? "" : current));
    setBatchCopiedId((current) => (current === itemId ? "" : current));
    setBatchNotice("");
  };

  if (project.records.length === 0) {
    return (
      <div className="handoff-empty card">
        <span className="handoff-empty-icon">
          <Icon name="shield" size={34} />
        </span>
        <span className="eyebrow">导出与还原</span>
        <h2>先完成一轮校对，再把文件交出去。</h2>
        <p>
          回到审阅工作台导入文件、确认要脱敏的命中项后，隐文会在本机生成脱敏副本与私密映射表，
          并在这里帮助你还原外部 AI 回复中的代号。
        </p>
        <button type="button" className="btn btn-primary" onClick={onGoReview}>
          <Icon name="arrowRight" size={16} /> 回到审阅工作台
        </button>
      </div>
    );
  }

  return (
    <div className="handoff-workspace">
      <section className="handoff-intro">
        <div>
          <span className="eyebrow">两步完成安全交接</span>
          <h2>副本向外，钥匙留在这里。</h2>
          <p>导出物只包含脱敏文件和代号；原始值保存在本机私密映射表中，不会写入脱敏副本。</p>
        </div>
        <div className="handoff-flow" aria-hidden="true">
          <span className="flow-node flow-file">
            <Icon name="fileDoc" size={19} /> 脱敏副本
          </span>
          <i>
            <Icon name="arrowRight" size={15} />
          </i>
          <span className="flow-node flow-ai">交给外部 AI</span>
          <i>
            <Icon name="arrowRight" size={15} />
          </i>
          <span className="flow-node flow-back">
            <Icon name="restore" size={17} /> 带代号带回
          </span>
        </div>
      </section>

      <div className="handoff-grid">
        <section className="card export-card">
          <header className="step-head">
            <span className="step-index">01</span>
            <div>
              <span className="eyebrow">脱敏导出</span>
              <h3>生成脱敏副本</h3>
            </div>
          </header>
          <p className="step-lead">
            仅替换已勾选采用的命中项。原件保持不变，所有结果写入项目自己的本地工作区。
          </p>

          <div className="export-metrics">
            <div>
              <strong>{project.records.length}</strong>
              <span>份文件副本</span>
            </div>
            <div>
              <strong className="accent-text">{project.stats.accepted}</strong>
              <span>处脱敏替换</span>
            </div>
            <div>
              <strong>{activeEntities}</strong>
              <span>个生效代号</span>
            </div>
          </div>

          {project.stats.accepted === 0 && (
            <div className="inline-note is-warning">
              <Icon name="info" size={16} />
              <span>当前没有已采用的命中项：仍可导出副本，但内容会保留原文，也没有可用于还原的代号。</span>
            </div>
          )}

          <div className="export-image-policy" data-testid="embedded-media-policy">
            <div className="export-image-policy-head">
              <strong>DOCX / PPTX 内嵌位图处理</strong>
              <span>项目级设置，仅对本机后续导出生效</span>
            </div>
            <div className="export-policy-options" role="radiogroup" aria-label="DOCX / PPTX 内嵌位图处理策略">
              <button
                type="button"
                role="radio"
                aria-checked={embeddedMediaPolicy === "strip"}
                className={`export-policy-option ${embeddedMediaPolicy === "strip" ? "is-active" : ""}`}
                disabled={exporting || !onEmbeddedMediaPolicyChange}
                onClick={() => void onEmbeddedMediaPolicyChange?.("strip")}
              >
                <strong>随载体移除</strong>
                <span>清除内嵌位图，OCR 命中不计入替换。</span>
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={embeddedMediaPolicy === "redact"}
                className={`export-policy-option ${embeddedMediaPolicy === "redact" ? "is-active" : ""}`}
                disabled={exporting || !onEmbeddedMediaPolicyChange}
                onClick={() => void onEmbeddedMediaPolicyChange?.("redact")}
              >
                <strong>原位像素擦除</strong>
                <span>仅安全位图：重绘代号并重编码；复杂载体仍移除并告警。</span>
              </button>
            </div>
          </div>

          <button
            type="button"
            className="btn btn-primary btn-large export-main-button"
            onClick={() => void handleGenerate()}
            disabled={exporting}
            data-testid="generate-export-button"
          >
            {exporting ? (
              <Icon name="loader" size={18} className="spin" />
            ) : (
              <Icon name="shield" size={18} />
            )}
            {exporting ? "正在生成并校验副本…" : latestExport ? "重新生成脱敏副本与映射表" : "生成脱敏副本与映射表"}
          </button>
          <p className="export-safe-note">
            <Icon name="lock" size={13} />
            生成过程中不会上传任何数据，也不会修改你的原始文件。
          </p>
          {exporting && exportTask && (
            <div className="export-task-panel" data-testid="export-task-progress" role="status" aria-live="polite">
              <div className="export-task-head">
                <span><Icon name="loader" size={14} className="spin" /> 本机后台任务</span>
                <strong>{exportTask.progress.completed} / {Math.max(1, exportTask.progress.total)} 个文件</strong>
              </div>
              <progress max={Math.max(1, exportTask.progress.total)} value={Math.min(exportTask.progress.completed, Math.max(1, exportTask.progress.total))} />
              <div className="export-task-foot">
                <span>{exportTask.progress.label}</span>
                {exportTask.cancellable && onCancelExport ? (
                  <button type="button" className="btn btn-secondary btn-small" onClick={onCancelExport} data-testid="cancel-export-button">
                    取消导出
                  </button>
                ) : exportTask.status === "cancelling" ? <span>正在等待安全检查点…</span> : null}
              </div>
              <p>取消会在文件、页面、帧及 OCR 行之间的安全检查点生效；当前底层调用结束后停止并清理临时副本，不发布、不改动原文件。</p>
            </div>
          )}

          {exportTasks.length > 0 && (
            <details className="export-task-history" data-testid="export-task-history" open={exporting || exportTasks.some((task) => task.status === "failed" || task.status === "interrupted")}>
              <summary>
                本机后台任务 <span>{exportTasks.length}</span>
              </summary>
              <div className="export-task-list">
                {exportTasks.map((task) => {
                  const retriable = task.status === "failed" || task.status === "interrupted" || task.status === "cancelled";
                  return (
                    <div className={`export-task-row is-${task.status}`} key={task.taskId} data-testid={`export-task-${task.taskId}`}>
                      <div className="export-task-row-head">
                        <strong>{TASK_STATUS_LABEL[task.status]}</strong>
                        <small>
                          {task.status === "queued" && task.queuePosition ? `第 ${task.queuePosition} 位 · ` : ""}
                          {formatLongDate(task.createdAt)} {formatClock(task.createdAt)}
                        </small>
                      </div>
                      <p>
                        {task.status === "succeeded" && task.resultSummary
                          ? `已生成 ${task.resultSummary.fileCount ?? 0} 份副本 · 替换 ${task.resultSummary.replacedCount ?? 0} 处 · 保留 ${task.resultSummary.retainedCount ?? 0} 处`
                          : task.status === "failed" || task.status === "interrupted"
                            ? task.error?.message ?? "任务未完成，可重新入队。"
                            : task.status === "cancelled"
                              ? "已取消，未发布新副本。"
                              : `${task.progress.label}（${task.progress.completed} / ${Math.max(1, task.progress.total)}）`}
                      </p>
                      {retriable && (
                        <button
                          type="button"
                          className="btn btn-secondary btn-small"
                          disabled={exporting || !onRetryExport}
                          onClick={() => void handleRetry(task.taskId)}
                          data-testid={`retry-task-${task.taskId}`}
                        >
                          <Icon name="loader" size={13} /> 按当前选择重新入队
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
              <p className="export-task-history-note">重试会按当前选择生成新修订，不覆盖旧副本；任务记录仅保存在这台电脑。</p>
            </details>
          )}

          {latestExport && (
            <div className="latest-export" data-testid="latest-export">
              <div className="export-success-row">
                <span className="success-mark">
                  <Icon name="checkCircle" size={19} />
                </span>
                <div>
                  <strong>最新导出已就绪</strong>
                  <p>
                    {formatLongDate(latestExport.createdAt ?? "")} {latestExport.createdAt ? formatClock(latestExport.createdAt) : ""}
                    <span>·</span>
                    {latestExport.exportId}
                  </p>
                </div>
                <span className="revision-chip">修订 v{latestExport.revision ?? project.revision}</span>
              </div>

              {latestExport.warnings.length > 0 && (
                <div className="inline-note is-warning">
                  <Icon name="alert" size={16} />
                  <div>
                    <strong>导出复检提示</strong>
                    <ul>
                      {latestExport.warnings.map((warning) => (
                        <li key={warning}>{warning}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}

              {latestReport && (
                <div className={`export-report ${latestReport.safeForExternalAI ? "is-safe" : "has-risk"}`} data-testid="export-report">
                  <div className="export-report-head">
                    <span className="export-report-mark">
                      <Icon name={latestReport.safeForExternalAI ? "shield" : "alert"} size={17} />
                    </span>
                    <div>
                      <strong>导出前复检摘要</strong>
                      <p>{latestReport.shareLabel}</p>
                    </div>
                    <span className={`report-verdict ${latestReport.safeForExternalAI ? "is-safe" : "has-risk"}`}>
                      {latestReport.safeForExternalAI ? "未发现原文保留" : "有内容保留原文"}
                    </span>
                  </div>
                  <div className="export-report-metrics">
                    <div><strong>{latestReport.totals.replaced}</strong><span>处已替换</span></div>
                    <div><strong>{latestReport.totals.retained}</strong><span>处保留原文</span></div>
                    <div><strong>{latestReport.totals.removedWithCarrier}</strong><span>处随载体移除</span></div>
                    <div><strong>{latestReport.totals.manualReplaced}</strong><span>处人工补标</span></div>
                  </div>
                  <div className="export-report-modes">
                    <span>代号 {latestReport.totals.modes.alias}</span>
                    <span>部分遮蔽 {latestReport.totals.modes.partial}</span>
                    <span>完全遮盖 {latestReport.totals.modes.full}</span>
                    <span>删除 {latestReport.totals.modes.blank}</span>
                  </div>
                  {latestReport.risks.length > 0 && (
                    <ul className="export-report-risks">
                      {latestReport.risks.map((risk) => (
                        <li key={risk.code} className={`is-${risk.severity}`}>
                          <strong>{risk.title}{risk.count > 0 ? ` · ${risk.count}` : ""}</strong>
                          <span>{risk.detail}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  {latestReport.files.length > 0 && (
                    <details className="export-report-files">
                      <summary>按文件查看复检结果</summary>
                      {latestReport.files.map((file) => (
                        <p key={file.recordId}>
                          <span>{file.name}</span>
                          <small>替换 {file.replaced} · 保留 {file.retained} · 随载体移除 {file.removedWithCarrier}</small>
                        </p>
                      ))}
                    </details>
                  )}
                  <p className="export-report-foot">摘要只含计数与边界提示，不包含原文或代号映射；不会上传任何数据。</p>
                </div>
              )}

              <div className="export-section-label">
                <span>脱敏后的文件副本</span>
                <small>{latestExport.files.length} 份</small>
              </div>
              <div className="exported-file-list">
                {latestExport.files.map((file) => (
                  <div className="exported-file-row" key={file.recordId}>
                    <span className={`format-icon ${file.format}`}>
                      <Icon name={FORMAT_ICON[file.format]} size={19} />
                    </span>
                    <div className="exported-file-meta">
                      <strong title={file.relativePath}>{file.name}</strong>
                      <small>
                        {formatBytes(file.size)}
                        {file.relativePath !== file.name ? ` · ${file.relativePath}` : ""}
                      </small>
                    </div>
                    {file.warnings.length > 0 && (
                      <span className="exported-warning" title={file.warnings.join("；")}>
                        {file.warnings.length} 条提示
                      </span>
                    )}
                    <a
                      className="btn btn-ghost btn-small download-link"
                      href={`/api/projects/${encodeURIComponent(project.id)}/exports/${encodeURIComponent(latestExport.exportId)}/files/${encodeURIComponent(file.recordId)}`}
                      download={file.name}
                      data-testid={`download-file-${file.recordId}`}
                    >
                      <Icon name="download" size={14} /> 下载副本
                    </a>
                  </div>
                ))}
              </div>

              <div className="mapping-card">
                <div className="mapping-card-head">
                  <span className="mapping-lock">
                    <Icon name="key" size={20} />
                  </span>
                  <div>
                    <strong>私密代号映射表</strong>
                    <p>仅含代号、变体与 Vault 引用，不含原值明文 · JSON · {latestExport.entityCount} 个实体</p>
                  </div>
                </div>
                <div className="mapping-actions">
                  <a
                    className="btn btn-dark"
                    href={`/api/projects/${encodeURIComponent(project.id)}/exports/${encodeURIComponent(latestExport.exportId)}/mapping`}
                    download={`alias-map-${latestExport.exportId}.json`}
                    data-testid="download-mapping"
                  >
                    <Icon name="download" size={16} /> 下载私密映射表
                  </a>
                </div>
                <p className="mapping-caution">
                  <Icon name="alert" size={14} />
                  还原需本机 Vault 配合，映射表请单独保存在可信设备，不要发给外部 AI 或与副本混放。
                </p>
              </div>

              <details className="local-paths">
                <summary>本地保存位置</summary>
                <dl>
                  <div>
                    <dt>脱敏副本</dt>
                    <dd title={latestExport.redactedDirectory}>{latestExport.redactedDirectory}</dd>
                  </div>
                  <div>
                    <dt>映射表</dt>
                    <dd title={latestExport.mappingPath}>{latestExport.mappingPath}</dd>
                  </div>
                </dl>
              </details>
            </div>
          )}

          {project.exports.length > 1 && (
            <details className="export-history">
              <summary>
                历史导出 <span>{project.exports.length}</span>
              </summary>
              <div className="export-history-list">
                {[...project.exports].reverse().map((item) => (
                  <div key={item.exportId} className={item.exportId === latestExport?.exportId ? "is-latest" : ""}>
                    <span>
                      {formatLongDate(item.createdAt ?? "")} {item.createdAt ? formatClock(item.createdAt) : ""}
                    </span>
                    <code>{item.exportId}</code>
                    <a
                      href={`/api/projects/${encodeURIComponent(project.id)}/exports/${encodeURIComponent(item.exportId)}/mapping`}
                      download={`alias-map-${item.exportId}.json`}
                    >
                      映射表
                    </a>
                  </div>
                ))}
              </div>
            </details>
          )}
        </section>

        <section className="card restore-card">
          <header className="step-head">
            <span className="step-index step-index-soft">02</span>
            <div>
              <span className="eyebrow">代号还原</span>
              <h3>还原原始信息</h3>
            </div>
          </header>
          <p className="step-lead">
            把外部 AI 返回的文本粘贴进来，直接用所选映射表还原；也可以加入队列，批量处理大段文本与本地文本文件。
          </p>

          <div className="restore-field">
            <div className="restore-field-head">
              <label htmlFor="export-select">使用哪一次导出的映射？</label>
              {project.exports.length === 0 && <span>尚未导出</span>}
            </div>
            <div className="select-wrap">
              <select
                id="export-select"
                data-testid="export-select"
                value={selectedExportId}
                disabled={project.exports.length === 0 || restoreBusy}
                onChange={(event) => {
                  setSelectedExportId(event.target.value);
                  setRestoreError("");
                }}
              >
                {project.exports.length === 0 ? (
                  <option value="">生成脱敏导出后可选择映射表</option>
                ) : (
                  [...project.exports].reverse().map((item) => (
                    <option key={item.exportId} value={item.exportId}>
                      {item.createdAt ? `${formatLongDate(item.createdAt)} ${formatClock(item.createdAt)}` : item.exportId}
                      {" · "}
                      修订 v{item.revision ?? "?"}
                      {item.exportId === project.lastExportId ? "（最新）" : ""}
                    </option>
                  ))
                )}
              </select>
              <Icon name="chevronDown" size={15} />
            </div>
          </div>

          <div className="restore-field">
            <div className="restore-field-head">
              <label htmlFor="restore-input">粘贴含代号的文本</label>
              <span>{input.length.toLocaleString("zh-CN")} 字符</span>
            </div>
            <textarea
              id="restore-input"
              data-testid="restore-input"
              className="restore-textarea"
              value={input}
              maxLength={MAX_RESTORE_CHARS}
              spellCheck={false}
              placeholder={"把外部 AI 返回的内容粘贴到这里，支持整段长文本，例如：\n\n请通知〈手机号1〉，合同已发送至〈邮箱1〉。\n如需一次还原多份文本，可导入本地 TXT、MD、CSV 等文本文件。"}
              onChange={(event) => {
                setInput(event.target.value);
                if (restoreError) setRestoreError("");
                if (result) {
                  setResult(null);
                  setCopied(false);
                  setCopyError("");
                }
              }}
            />
          </div>

          {restoreError && (
            <p className="restore-error" role="alert" data-testid="restore-error">
              <Icon name="alert" size={14} /> {restoreError}
            </p>
          )}

          <button
            type="button"
            className="btn btn-primary btn-large restore-main-button"
            onClick={() => void handleRestore()}
            disabled={restoreBusy || !input.trim() || !selectedExport}
            data-testid="restore-button"
          >
            {restoring ? <Icon name="loader" size={17} className="spin" /> : <Icon name="restore" size={17} />}
            {restoring ? "正在本机还原…" : "还原原始信息"}
          </button>
          <p className="restore-hint">
            <Icon name="lock" size={13} />
                还原在本机完成，只替换「所选导出映射中已采用的代号」，未匹配的代号保持原样。
          </p>

          {result && (
            <div className="restore-result" data-testid="restore-result">
              <div className="restore-result-head">
                <div>
                  <span className="eyebrow">还原结果</span>
                  <h4>
                    {result.replaced > 0 ? "原始信息已还原" : "文本已扫描，未找到匹配代号"}
                  </h4>
                </div>
                <div className="restore-result-actions">
                  <button
                    type="button"
                    className="btn btn-ghost btn-small"
                    onClick={() => void copyRestoredText(result.text, "single")}
                  >
                    <Icon name={copied ? "check" : "copy"} size={14} />
                    {copied ? "已复制" : "复制结果"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost btn-small"
                    onClick={() => downloadRestoredText(result.text, restoredDownloadName(`${project.name}-还原结果`, "还原结果"))}
                    data-testid="download-restore-result"
                  >
                    <Icon name="download" size={14} /> 下载 TXT
                  </button>
                </div>
              </div>
              <div className="restore-result-stats">
                <span>
                  <strong>{result.replaced}</strong> 处代号已还原
                </span>
                <span>
                  <strong>{result.usedAliases}</strong> 个实体被使用
                </span>
              </div>
              {result.replaced === 0 && (
                <div className="inline-note is-warning">
                  <Icon name="info" size={15} />
                  <span>
                    请确认使用了正确的导出映射，且文本中的代号没有被改写（包括〈〉、空格或标点）。还原不会猜测或替换近似文本。
                  </span>
                </div>
              )}
              {copyError && <p className="copy-error">{copyError}</p>}
              <textarea
                className="restore-output"
                data-testid="restore-output"
                readOnly
                value={result.text}
                spellCheck={false}
                aria-label="还原后的文本"
                onFocus={(event) => event.currentTarget.select()}
              />
              <p className="restore-result-foot">
                <Icon name="shield" size={13} />
                结果仅显示在当前页面，不会写回导出文件，也不会修改映射表。
              </p>
            </div>
          )}

          <section className="restore-batch" aria-labelledby="restore-batch-title" data-testid="restore-batch">
            <div className="restore-batch-head">
              <div>
                <span className="eyebrow">批量代号还原</span>
                <h4 id="restore-batch-title">大段文本与本地文本文件</h4>
              </div>
              <span className="batch-limit-badge">单批最多 {MAX_BATCH_ITEMS} 项</span>
            </div>
            <p className="restore-batch-lead">
              把当前粘贴的内容加入队列，或导入多份纯文本文件。每项都使用上方所选的本机映射逐项还原，单篇可含多处代号。
            </p>

            <input
              ref={fileInputRef}
              id="restore-text-files"
              data-testid="restore-file-input"
              className="restore-file-input"
              type="file"
              multiple
              accept={TEXT_FILE_ACCEPT}
              aria-label="导入本地文本文件"
              onChange={(event) => void handleTextFilesSelected(event)}
            />
            <div className="restore-batch-actions">
              <button
                type="button"
                className="btn btn-ghost btn-small"
                onClick={() => fileInputRef.current?.click()}
                disabled={restoreBusy || batchItems.length >= MAX_BATCH_ITEMS}
                data-testid="import-text-files"
              >
                <Icon name={batchImporting ? "loader" : "upload"} size={14} className={batchImporting ? "spin" : undefined} />
                {batchImporting ? "正在读取本地文件…" : "导入本地文本文件"}
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-small"
                onClick={handleAddPasteToBatch}
                disabled={restoreBusy || !input.trim() || batchItems.length >= MAX_BATCH_ITEMS}
                data-testid="add-paste-batch"
              >
                <Icon name="plus" size={14} /> 把当前粘贴加入队列
              </button>
              <button
                type="button"
                className="btn btn-dark btn-small batch-run-button"
                onClick={() => void handleBatchRestore()}
                disabled={restoreBusy || !selectedExport || actionableBatchCount === 0}
                data-testid="batch-restore-button"
              >
                <Icon name={batchRunning ? "loader" : "layers"} size={14} className={batchRunning ? "spin" : undefined} />
                {batchRunning && batchProgress
                  ? `正在还原 ${Math.min(batchProgress.finished + 1, batchProgress.total)} / ${batchProgress.total}…`
                  : `批量还原 ${actionableBatchCount} 项`}
              </button>
              {batchRunning && (
                <button
                  type="button"
                  className="btn btn-ghost btn-small"
                  onClick={handleBatchCancel}
                  data-testid="batch-cancel-button"
                >
                  <Icon name="close" size={14} /> 取消批量还原
                </button>
              )}
            </div>
            <p className="restore-batch-privacy">
              <Icon name="lock" size={12} />
              本地文本在浏览器内解码，只发送给本机回环服务；不在浏览器存储中落盘，不请求任何外部服务。支持 UTF-8、带 BOM 的 UTF-16 与 GB18030。
            </p>

            {batchNotice && (
              <p className="restore-batch-notice" role="status" data-testid="batch-notice">
                <Icon name="info" size={14} /> {batchNotice}
              </p>
            )}
            {batchRunning && batchProgress && activeBatchName && (
              <div className="batch-progress" data-testid="batch-progress">
                <div className="batch-progress-head">
                  <span>正在本机还原</span>
                  <strong title={activeBatchName}>{activeBatchName}</strong>
                </div>
                <progress max={batchProgress.total} value={batchProgress.finished} aria-label="批量还原进度" />
              </div>
            )}

            {batchItems.length > 0 && (
              <>
                <div className="batch-summary" data-testid="batch-summary">
                  <span>队列 <strong>{batchItems.length}</strong> 项</span>
                  <span>已还原 <strong>{completedBatchCount}</strong> 项</span>
                  {failedBatchCount > 0 && <span className="is-error">未完成 <strong>{failedBatchCount}</strong> 项</span>}
                </div>
                {batchCopyError && (
                  <p className="copy-error batch-copy-error" role="alert">
                    <Icon name="alert" size={13} /> {batchCopyError}
                  </p>
                )}
                <ul className="restore-batch-list" data-testid="batch-list">
                  {batchItems.map((item, index) => (
                    <li
                      key={item.id}
                      className={`batch-item is-${item.status}`}
                      data-testid={`batch-item-${index}`}
                      data-status={item.status}
                    >
                      <div className="batch-item-head">
                        <span className="batch-item-mark" aria-hidden="true">
                          <Icon
                            name={
                              item.status === "done"
                                ? "check"
                                : item.status === "error"
                                  ? "alert"
                                  : item.status === "restoring"
                                    ? "loader"
                                    : item.source === "file"
                                      ? "file"
                                      : "clipboard"
                            }
                            size={14}
                            className={item.status === "restoring" ? "spin" : undefined}
                          />
                        </span>
                        <div className="batch-item-title">
                          <strong title={item.name}>{item.name}</strong>
                          <span>
                            {item.source === "file"
                              ? `本地文本 · ${formatBytes(item.size ?? 0)}${item.encoding ? ` · ${item.encoding}` : ""}`
                              : "粘贴文本"}
                            {item.chars > 0 ? ` · ${formatRestoreChars(item.chars)}` : ""}
                          </span>
                        </div>
                        <span className={`batch-status is-${item.status}`} data-testid={`batch-status-${index}`}>
                          {BATCH_STATUS_LABEL[item.status]}
                        </span>
                        <button
                          type="button"
                          className="batch-remove"
                          onClick={() => handleRemoveBatchItem(item.id)}
                          disabled={restoreBusy}
                          aria-label={`移除批量项 ${item.name}`}
                          title="从队列移除"
                        >
                          <Icon name="close" size={13} />
                        </button>
                      </div>

                      {item.status === "pending" && (
                        <p className="batch-item-hint">等待按当前所选导出映射还原。</p>
                      )}
                      {item.status === "restoring" && (
                        <p className="batch-item-hint">正在本机替换代号，不会上传文本。</p>
                      )}
                      {item.status === "done" && item.result && (
                        <div className="batch-item-result" data-testid={`batch-result-${index}`}>
                          <div className="batch-item-stats">
                            <span>
                              {item.result.replaced > 0 ? (
                                <>
                                  已还原 <strong>{item.result.replaced}</strong> 处代号
                                </>
                              ) : (
                                "已扫描，未找到匹配代号"
                              )}
                            </span>
                            <span>
                              <strong>{item.result.usedAliases}</strong> 个实体
                            </span>
                          </div>
                          <div className="batch-item-actions">
                            <button
                              type="button"
                              className="btn btn-ghost btn-small"
                              onClick={() =>
                                setViewedBatchId((current) => (current === item.id ? "" : item.id))
                              }
                              aria-expanded={viewedBatchId === item.id}
                              data-testid={`batch-view-${index}`}
                            >
                              <Icon name="file" size={14} />
                              {viewedBatchId === item.id ? "收起结果" : "查看结果"}
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-small"
                              onClick={() => void copyRestoredText(item.result?.text ?? "", "batch", item.id)}
                              data-testid={`batch-copy-${index}`}
                            >
                              <Icon name={batchCopiedId === item.id ? "check" : "copy"} size={14} />
                              {batchCopiedId === item.id ? "已复制" : "复制"}
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-small"
                              onClick={() => downloadRestoredText(item.result?.text ?? "", item.downloadName)}
                              data-testid={`batch-download-${index}`}
                            >
                              <Icon name="download" size={14} /> 下载 TXT
                            </button>
                          </div>
                        </div>
                      )}
                      {item.status === "error" && item.error && (
                        <p className="batch-item-error" role="alert">
                          <Icon name="alert" size={13} /> {item.error}
                          {item.input !== undefined ? " 原文仍留在队列中，可再次批量重试。" : ""}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>

                {viewedBatchItem?.result && (
                  <div className="batch-preview" data-testid="batch-preview">
                    <div className="batch-preview-head">
                      <div>
                        <span className="eyebrow">已还原文本</span>
                        <strong title={viewedBatchItem.name}>{viewedBatchItem.name}</strong>
                      </div>
                      <button
                        type="button"
                        className="btn btn-ghost btn-small"
                        onClick={() => setViewedBatchId("")}
                      >
                        <Icon name="close" size={13} /> 收起预览
                      </button>
                    </div>
                    <textarea
                      className="restore-output batch-output"
                      data-testid="batch-output"
                      readOnly
                      value={viewedBatchItem.result.text}
                      spellCheck={false}
                      aria-label={`已还原的批量文本：${viewedBatchItem.name}`}
                      onFocus={(event) => event.currentTarget.select()}
                    />
                    <p className="restore-result-foot">
                      <Icon name="shield" size={13} />
                      批量结果只保留在当前页面内存中，不会写入映射表、原文件或浏览器存储。
                    </p>
                  </div>
                )}
              </>
            )}
          </section>
            <FileRestorePanel projectId={project.id} exportId={selectedExport ? selectedExport.exportId : ""} />
        </section>
      </div>
    </div>
  );
}
