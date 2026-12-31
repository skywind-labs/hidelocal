import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from "react";
import {
  ApiError,
  getRecord,
  getRecordRedactedPreview,
  getReviewPlan,
  restoreHitReviews,
  reviewHit,
  submitReviewBatch,
  updateCategories,
  updateEntityAlias,
} from "../api";
import { formatBytes, formatLabel } from "../format";
import type {
  ExportResult,
  Hit,
  ImportState,
  MainTab,
  Project,
  RecordCoverage,
  RecordDetail,
  RedactedPreviewUnit,
  RedactionPreview,
  ReviewBlocker,
  ReviewCategory,
  ReviewPlan,
  ReviewStatus,
} from "../types";
import { Icon } from "./Icons";

type ScanStep = "scan" | "categories" | "preview";
type NotifyKind = "success" | "error" | "info";

interface ReviewFlowV2Props {
  project: Project;
  step: MainTab;
  selectedRecordId: string | null;
  importer: ImportState;
  exporting: boolean;
  recentExportResult: ExportResult | null;
  onImportFiles: (files: File[]) => void | Promise<void>;
  onCancelImport: () => void;
  onRefresh: (project: Project) => void;
  onExport: () => Promise<ExportResult | null>;
  onStepChange: (step: ScanStep) => void;
  onSelectRecord: (recordId: string) => void;
  onOpenHandoff: () => void;
  notify: (message: string, kind?: NotifyKind) => void;
}

interface ReviewHistoryChange {
  hitId: string;
  recordId: string;
  before: ReviewStatus;
  after: ReviewStatus;
}

interface ReviewHistoryEntry {
  label: string;
  changes: ReviewHistoryChange[];
}

const REVIEW_HISTORY_LIMIT = 20;

const STEP_DEFINITIONS: { id: ScanStep; number: string; title: string; caption: string; icon: "scan" | "layers" | "shield" }[] = [
  { id: "scan", number: "01", title: "识别与确认", caption: "看清每一处敏感信息", icon: "scan" },
  { id: "categories", number: "02", title: "类别选择", caption: "决定哪些类别需要处理", icon: "layers" },
  { id: "preview", number: "03", title: "结果预览与导出", caption: "检查、调整并生成脱敏副本", icon: "shield" },
];

const CATEGORY_GROUPS: { title: string; ids: string[] }[] = [
  { title: "人员与组织", ids: ["person", "job_title", "department", "organization", "project_name"] },
  { title: "联系方式与证件", ids: ["phone", "landline", "id_card", "email", "bank_card", "passport", "license_plate", "vin", "credit_code"] },
  { title: "业务与位置", ids: ["amount", "address", "technical_asset"] },
  { title: "自定义与补充", ids: ["custom", "manual", "other"] },
];

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) return error.message || fallback;
  if (error instanceof Error) return error.message || fallback;
  return fallback;
}

function stepIsPrimary(step: MainTab): step is ScanStep {
  return step === "scan" || step === "categories" || step === "preview";
}

function categoryProgress(item: ReviewCategory): string {
  const parts: string[] = [];
  if (item.counts.pending > 0) parts.push(`${item.counts.pending} 待确认`);
  if (item.counts.accepted > 0) parts.push(`已接受 ${item.counts.accepted}`);
  if (item.counts.suggestion > 0) parts.push(`建议复核 ${item.counts.suggestion}`);
  if (item.counts.rejected > 0) parts.push(`已保留 ${item.counts.rejected}`);
  return `${item.selected ? "参与脱敏" : "类别已关闭"} · ${parts.join(" · ") || "暂无命中"}`;
}

function statusLabel(hit: Hit): string {
  if (hit.status === "accepted") {
    if (hit.detailStatus === "disabled" || hit.enabled === false) return "已接受 · 类别关闭";
    return "已接受脱敏";
  }
  if (hit.status === "pending_review") return "待确认";
  if (hit.status === "suggestion") return "建议复核";
  return "保留原文";
}

function statusTone(hit: Hit): string {
  if (hit.status === "accepted") {
    if (hit.detailStatus === "disabled" || hit.enabled === false) return "is-muted";
    return "is-safe";
  }
  if (hit.status === "rejected") return "is-retained";
  if (hit.status === "suggestion") return "is-suggestion";
  return "is-warning";
}

function confidenceText(hit: Hit): string {
  if (hit.confidenceLevel === "high") return "高置信";
  if (hit.confidenceLevel === "medium") return "中置信";
  if (hit.confidenceLevel === "low") return "低置信";
  return `置信度 ${Math.round(hit.confidence * 100)}%`;
}

function sourceText(hit: Hit): string {
  if (hit.source === "manual") return "手动补标";
  if (hit.source === "project_rule") return "项目关键词";
  if (hit.source === "builtin") return "内置规则";
  return hit.source || "规则命中";
}

function hitContext(hit: Hit, detail?: RecordDetail): ReactNode {
  const unit = detail?.units.find((item) => item.id === hit.unitId);
  if (unit && hit.start >= 0 && hit.end <= unit.text.length && hit.start <= hit.end) {
    const start = Math.max(0, hit.start - 30);
    const end = Math.min(unit.text.length, hit.end + 36);
    return (
      <>
        {start > 0 ? "…" : ""}
        {unit.text.slice(start, hit.start)}
        <mark className="v2-hit-mark">{unit.text.slice(hit.start, hit.end)}</mark>
        {unit.text.slice(hit.end, end)}
        {end < unit.text.length ? "…" : ""}
      </>
    );
  }
  const context = hit.context ?? "";
  if (!context) return <span className="v2-hit-placeholder">原文片段已隐藏</span>;
  const index = context.indexOf(hit.value);
  if (index < 0) return context;
  return (
    <>
      {context.slice(0, index)}
      <mark className="v2-hit-mark">{hit.value}</mark>
      {context.slice(index + hit.value.length)}
    </>
  );
}

function AliasEditor({ hit, onSave }: { hit: Hit; onSave: (alias: string) => Promise<void> }) {
  const [value, setValue] = useState(hit.alias);
  const [saving, setSaving] = useState(false);
  useEffect(() => setValue(hit.alias), [hit.alias]);
  if (!hit.entityId) return null;
  const trimmed = value.trim();
  const save = async () => {
    if (!trimmed || trimmed === hit.alias || saving) return;
    setSaving(true);
    try {
      await onSave(trimmed);
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="v2-alias-editor">
      <span className="v2-alias-caption">统一代号</span>
      <input
        aria-label={`${hit.value} 的替换代号`}
        value={value}
        maxLength={80}
        onChange={(event) => setValue(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") void save();
        }}
        placeholder="此实体的统一替换代号"
      />
      <button type="button" className="btn btn-ghost btn-sm" disabled={!trimmed || trimmed === hit.alias || saving} onClick={() => void save()}>
        {saving ? <Icon name="loader" size={13} className="spin" /> : "应用代号"}
      </button>
    </div>
  );
}

function BlockerList({ items, tone }: { items: ReviewBlocker[]; tone: "blocking" | "warning" }) {
  if (items.length === 0) return null;
  return (
    <ul className={`v2-alert-list ${tone === "blocking" ? "is-blocking" : "is-warning"}`}>
      {items.map((item, index) => (
        <li key={`${item.code}-${item.recordId ?? "project"}-${index}`}>
          <Icon name={tone === "blocking" ? "alert" : "info"} size={15} />
          <div>
            <strong>{item.title}{item.count > 1 ? `（${item.count}）` : ""}</strong>
            <span>{item.detail}</span>
          </div>
        </li>
      ))}
    </ul>
  );
}

function CoverageNote({ coverage }: { coverage: RecordCoverage }) {
  if (coverage.status === "complete" && coverage.formatNotes.length === 0) return null;
  return (
    <div className="v2-coverage-note">
      <Icon name="info" size={14} />
      <div>
        <strong>{coverage.status === "complete" ? "格式提示" : "检查存在边界，请人工核对"}</strong>
        {[...coverage.issues, ...coverage.formatNotes].map((item, index) => (
          <span key={`${item}-${index}`}>{item}</span>
        ))}
      </div>
    </div>
  );
}

function splitDiff(before: string, after: string) {
  let prefix = 0;
  const maxPrefix = Math.min(before.length, after.length);
  while (prefix < maxPrefix && before[prefix] === after[prefix]) prefix += 1;
  let suffix = 0;
  const maxSuffix = Math.min(before.length - prefix, after.length - prefix);
  while (suffix < maxSuffix && before[before.length - 1 - suffix] === after[after.length - 1 - suffix]) suffix += 1;
  return {
    prefix: before.slice(0, prefix),
    removed: before.slice(prefix, before.length - suffix),
    added: after.slice(prefix, after.length - suffix),
    suffix: before.slice(before.length - suffix),
  };
}

function PreviewPair({ original, unit }: { original?: string; unit: RedactedPreviewUnit }) {
  if (unit.removedOnExport) {
    return (
      <div className="v2-pair is-removed">
        <div className="v2-pair-side">
          <span className="v2-pair-caption">原文</span>
          <p>{original ?? "—"}</p>
        </div>
        <div className="v2-pair-arrow"><Icon name="chevronRight" size={16} /></div>
        <div className="v2-pair-side is-redacted">
          <span className="v2-pair-caption">脱敏副本</span>
          <p className="v2-removed-copy"><Icon name="shieldOff" size={15} /> 随嵌入载体整体移除，不进入脱敏副本</p>
        </div>
      </div>
    );
  }
  const source = original ?? unit.text;
  const diff = splitDiff(source, unit.text);
  const changed = Boolean(diff.removed || diff.added);
  return (
    <div className={`v2-pair ${changed ? "is-changed" : "is-same"}`}>
      <div className="v2-pair-side">
        <span className="v2-pair-caption">原文</span>
        <p>{diff.prefix}{diff.removed ? <del>{diff.removed}</del> : null}{diff.suffix}</p>
      </div>
      <div className="v2-pair-arrow"><Icon name="chevronRight" size={16} /></div>
      <div className="v2-pair-side is-redacted">
        <span className="v2-pair-caption">脱敏副本</span>
        <p>{diff.prefix}{diff.added ? <ins>{diff.added}</ins> : null}{diff.suffix}{unit.omitted ? <em className="v2-omitted">（嵌入对象未渲染）</em> : null}</p>
      </div>
    </div>
  );
}

export function ReviewFlowV2({
  project,
  step,
  selectedRecordId,
  importer,
  exporting,
  recentExportResult,
  onImportFiles,
  onCancelImport,
  onRefresh,
  onExport,
  onStepChange,
  onSelectRecord,
  onOpenHandoff,
  notify,
}: ReviewFlowV2Props) {
  const [plan, setPlan] = useState<ReviewPlan | null>(null);
  const [planLoading, setPlanLoading] = useState(true);
  const [planError, setPlanError] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [draftCategories, setDraftCategories] = useState<Set<string>>(new Set());
  const [activeCategory, setActiveCategory] = useState<string | null>(null);
  const [details, setDetails] = useState<Record<string, RecordDetail>>({});
  const [detailsLoading, setDetailsLoading] = useState(false);
  const [busyHitId, setBusyHitId] = useState<string | null>(null);
  const [savingCategories, setSavingCategories] = useState(false);
  const [previewId, setPreviewId] = useState<string | null>(selectedRecordId ?? project.records[0]?.recordId ?? null);
  const [preview, setPreview] = useState<RedactionPreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [previewTick, setPreviewTick] = useState(0);
  const [previewFilter, setPreviewFilter] = useState("all");
  const [exportResult, setExportResult] = useState<ExportResult | null>(null);
  const [dragging, setDragging] = useState(false);
  const [undoStack, setUndoStack] = useState<ReviewHistoryEntry[]>([]);
  const [redoStack, setRedoStack] = useState<ReviewHistoryEntry[]>([]);
  const [historyBusy, setHistoryBusy] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const folderInputRef = useRef<HTMLInputElement>(null);

  const syncPlan = useCallback((next: ReviewPlan) => {
    setPlan(next);
    setDraftCategories(new Set(next.categorySelection));
    setActiveCategory((current) => {
      if (current && next.categories.some((item) => item.id === current)) return current;
      return next.categories.find((item) => item.counts.total > 0)?.id ?? null;
    });
    setPreviewId((current) => {
      if (current && next.records.some((item) => item.recordId === current)) return current;
      return next.records[0]?.recordId ?? null;
    });
  }, []);

  useEffect(() => {
    if (selectedRecordId && project.records.some((record) => record.recordId === selectedRecordId)) {
      setPreviewId(selectedRecordId);
    }
  }, [selectedRecordId, project.records]);

  useEffect(() => {
    // Undo history is scoped to one project. Switching projects must never
    // replay a hit ID from another project.
    setUndoStack([]);
    setRedoStack([]);
  }, [project.id]);

  useEffect(() => {
    if (
      recentExportResult &&
      recentExportResult.project.id === project.id &&
      recentExportResult.project.revision === project.revision
    ) {
      setExportResult(recentExportResult);
    } else {
      // 导出后一旦继续审阅或调整类别，上一份“导出完成”不再对应当前计划。
      setExportResult(null);
    }
  }, [recentExportResult, project.id, project.revision]);

  const fetchPlan = useCallback(async (syncDraft = true) => {
    try {
      const next = await getReviewPlan(project.id);
      if (syncDraft) syncPlan(next);
      else setPlan(next);
      setPlanError("");
      return next;
    } catch (error) {
      setPlanError(errorMessage(error, "无法读取审阅计划，请确认本机服务仍在运行。"));
      return null;
    }
  }, [project.id, syncPlan]);

  useEffect(() => {
    if (!stepIsPrimary(step)) return;
    let cancelled = false;
    setPlanLoading(true);
    getReviewPlan(project.id)
      .then((next) => {
        if (cancelled) return;
        syncPlan(next);
        setPlanError("");
      })
      .catch((error) => {
        if (!cancelled) setPlanError(errorMessage(error, "无法读取审阅计划，请确认本机服务仍在运行。"));
      })
      .finally(() => {
        if (!cancelled) setPlanLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [project.id, project.revision, step, previewTick, syncPlan]);

  const refreshPlanSilently = useCallback(async () => {
    setRefreshing(true);
    try {
      const next = await fetchPlan(false);
      if (next) notify("识别结果已刷新。", "success");
    } finally {
      setRefreshing(false);
    }
  }, [fetchPlan, notify]);

  const refreshDetail = useCallback(async (recordId: string) => {
    try {
      const detail = await getRecord(project.id, recordId);
      setDetails((previous) => ({ ...previous, [recordId]: detail }));
      return detail;
    } catch {
      return null;
    }
  }, [project.id]);

  useEffect(() => {
    if (step !== "scan" || !activeCategory || !plan) return;
    let cancelled = false;
    const missing = plan.records
      .filter((record) => (record.categories[activeCategory]?.total ?? 0) > 0 && !details[record.recordId])
      .map((record) => record.recordId);
    if (missing.length === 0) {
      setDetailsLoading(false);
      return;
    }
    setDetailsLoading(true);
    Promise.all(
      missing.map(async (recordId) => {
        try {
          return [recordId, await getRecord(project.id, recordId)] as const;
        } catch {
          return null;
        }
      }),
    ).then((pairs) => {
      if (cancelled) return;
      const loaded = pairs.filter((pair): pair is readonly [string, RecordDetail] => pair !== null);
      setDetails((previous) => {
        const next = { ...previous };
        for (const [recordId, detail] of loaded) next[recordId] = detail;
        return next;
      });
    }).finally(() => {
      if (!cancelled) setDetailsLoading(false);
    });
    return () => {
      cancelled = true;
    };
  // details 只用于判断是否已缓存；主动拉取命中详情不需重新触发本 effect。
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, activeCategory, plan, project.id]);

  useEffect(() => {
    if (step !== "preview" || !previewId) {
      setPreview(null);
      setPreviewLoading(false);
      return;
    }
    let cancelled = false;
    setPreviewLoading(true);
    setPreviewError("");
    Promise.all([getRecordRedactedPreview(project.id, previewId), getRecord(project.id, previewId)])
      .then(([nextPreview, detail]) => {
        if (cancelled) return;
        setPreview(nextPreview);
        setDetails((previous) => ({ ...previous, [previewId]: detail }));
      })
      .catch((error) => {
        if (!cancelled) {
          setPreview(null);
          setPreviewError(errorMessage(error, "无法生成脱敏结果预览。"));
        }
      })
      .finally(() => {
        if (!cancelled) setPreviewLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [step, project.id, project.revision, previewId, previewTick]);

  const changeStatus = async (hit: Hit, status: ReviewStatus) => {
    if (busyHitId || status === hit.status) return;
    const previousStatus = hit.status;
    const actionLabel = status === "accepted" ? "接受为脱敏项" : status === "rejected" ? "保留原文" : "更新审阅状态";
    setBusyHitId(hit.id);
    try {
      const updated = await reviewHit(project.id, hit.id, status);
      onRefresh(updated);
      const [nextPlan] = await Promise.all([getReviewPlan(project.id), refreshDetail(hit.recordId)]);
      setPlan(nextPlan);
      setPreviewTick((value) => value + 1);
      if (!hit.manual) {
        const entry: ReviewHistoryEntry = {
          label: `${actionLabel}：${hit.displayLabel}「${hit.value.length > 22 ? `${hit.value.slice(0, 22)}…` : hit.value}」`,
          changes: [{ hitId: hit.id, recordId: hit.recordId, before: previousStatus, after: status }],
        };
        setUndoStack((previous) => [...previous.slice(-(REVIEW_HISTORY_LIMIT - 1)), entry]);
        setRedoStack([]);
      }
      notify(status === "accepted" ? "已接受为脱敏项。" : status === "rejected" ? "已保留原文。" : "审阅状态已更新。", "success");
    } catch (error) {
      notify(errorMessage(error, "保存审阅结果失败，请重试。"), "error");
    } finally {
      setBusyHitId(null);
    }
  };

  const batchReview = async (status: "accepted" | "rejected") => {
    if (busyHitId || detailsLoading || !activeCategory || !activeRecordCategory?.selected) return;
    const targetItems = activeHits.filter(({ hit }) => hit.status !== status);
    if (targetItems.length === 0) {
      notify(status === "accepted" ? "本类识别项已全部接受。" : "本类识别项已全部保留原文。", "info");
      return;
    }
    const targets = targetItems.map(({ hit }) => hit.id);
    // A manual mark is removed by a retain action, so that action cannot be
    // replayed from status alone. Only offer undo for fully restorable batches.
    const historyEntry: ReviewHistoryEntry | null = targetItems.every(({ hit }) => !hit.manual)
      ? {
          label: `${status === "accepted" ? "批量接受" : "批量保留原文"} ${targets.length} 处`,
          changes: targetItems.map(({ hit }) => ({
            hitId: hit.id,
            recordId: hit.recordId,
            before: hit.status,
            after: status,
          })),
        }
      : null;
    setBusyHitId("__batch__");
    try {
      let updated: Project | null = null;
      // 服务端单次上限 5000 条；更大的项目自动分批，仍全部走同一个批量审阅接口。
      for (let index = 0; index < targets.length; index += 5000) {
        updated = await submitReviewBatch(project.id, targets.slice(index, index + 5000), status);
      }
      if (updated) onRefresh(updated);
      const recordIds = Array.from(new Set(targetItems.map(({ hit }) => hit.recordId)));
      const [nextPlan] = await Promise.all([getReviewPlan(project.id), ...recordIds.map((recordId) => refreshDetail(recordId))]);
      setPlan(nextPlan);
      setPreviewTick((value) => value + 1);
      if (historyEntry) {
        setUndoStack((previous) => [...previous.slice(-(REVIEW_HISTORY_LIMIT - 1)), historyEntry]);
        setRedoStack([]);
      }
      notify(
        status === "accepted" ? `已批量接受 ${targets.length} 处为脱敏项。` : `已批量保留 ${targets.length} 处原文。`,
        "success",
      );
    } catch (error) {
      notify(errorMessage(error, "批量保存审阅结果失败，请重试。"), "error");
    } finally {
      setBusyHitId(null);
    }
  };

  const applyHistory = async (direction: "undo" | "redo") => {
    if (historyBusy || busyHitId || savingCategories || exporting || importer.active) return;
    const source = direction === "undo" ? undoStack : redoStack;
    const entry = source[source.length - 1];
    if (!entry) return;
    setHistoryBusy(true);
    try {
      const ordered = direction === "undo" ? [...entry.changes].reverse() : entry.changes;
      let updated: Project | null = null;
      for (let index = 0; index < ordered.length; index += 5000) {
        updated = await restoreHitReviews(
          project.id,
          ordered.slice(index, index + 5000).map((change) => ({
            hitId: change.hitId,
            status: direction === "undo" ? change.before : change.after,
          })),
        );
      }
      if (updated) onRefresh(updated);
      const recordIds = Array.from(new Set(entry.changes.map((change) => change.recordId)));
      const [nextPlan] = await Promise.all([
        getReviewPlan(project.id),
        ...recordIds.map((recordId) => refreshDetail(recordId)),
      ]);
      setPlan(nextPlan);
      setPreviewTick((value) => value + 1);
      if (direction === "undo") {
        setUndoStack((previous) => previous.slice(0, -1));
        setRedoStack((previous) => [...previous.slice(-(REVIEW_HISTORY_LIMIT - 1)), entry]);
      } else {
        setRedoStack((previous) => previous.slice(0, -1));
        setUndoStack((previous) => [...previous.slice(-(REVIEW_HISTORY_LIMIT - 1)), entry]);
      }
      notify(direction === "undo" ? `已撤销：${entry.label}` : `已重做：${entry.label}`, "success");
    } catch (error) {
      notify(errorMessage(error, direction === "undo" ? "撤销失败，审阅状态未改变，请重试。" : "重做失败，审阅状态未改变，请重试。"), "error");
    } finally {
      setHistoryBusy(false);
    }
  };

  const saveAlias = async (hit: Hit, alias: string) => {
    if (!hit.entityId) return;
    try {
      const updated = await updateEntityAlias(project.id, hit.entityId, alias);
      onRefresh(updated);
      await Promise.all([fetchPlan(false), refreshDetail(hit.recordId)]);
      setPreviewTick((value) => value + 1);
      notify("统一代号已应用，所有同实体命中会一起更新。", "success");
    } catch (error) {
      notify(errorMessage(error, "代号未保存，请检查后重试。"), "error");
    }
  };

  const toggleDraft = (id: string, checked: boolean) => {
    setDraftCategories((previous) => {
      const next = new Set(previous);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  };

  const saveCategories = async (next: Set<string>) => {
    if (!plan || savingCategories) return;
    setSavingCategories(true);
    try {
      const ordered = plan.categories.filter((item) => next.has(item.id)).map((item) => item.id);
      const updated = await updateCategories(project.id, ordered);
      onRefresh(updated);
      const nextPlan = await getReviewPlan(project.id);
      syncPlan(nextPlan);
      setPreviewTick((value) => value + 1);
      notify("识别类别已保存，脱敏计划已重新计算。", "success");
      onStepChange("preview");
    } catch (error) {
      notify(errorMessage(error, "类别选择未保存，请重试。"), "error");
    } finally {
      setSavingCategories(false);
    }
  };

  const runExport = async () => {
    if (!plan?.summary.canExport || exporting) return;
    setExportResult(null);
    const result = await onExport();
    if (result) {
      setExportResult(result);
      if (result.report?.safeForExternalAI === false) {
        notify("脱敏副本已生成，但仍有保留原文的风险项，请先人工复核后再决定是否外发。", "info");
      } else {
        notify("脱敏副本已导出，可安全审阅或交给外部 AI。", "success");
      }
    }
  };

  const acceptFiles = (picked: File[]) => {
    if (picked.length === 0) return;
    if (importingActive(importer)) return;
    if (exporting) {
      notify("正在导出，请稍候再导入。", "info");
      return;
    }
    void onImportFiles(picked);
  };

  const onDropFiles = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    acceptFiles(Array.from(event.dataTransfer.files ?? []));
  };

  const activeRecordCategory = plan?.categories.find((item) => item.id === activeCategory) ?? null;
  const activeRecords = useMemo(() => {
    if (!plan || !activeCategory) return [];
    return plan.records.filter((record) => (record.categories[activeCategory]?.total ?? 0) > 0);
  }, [plan, activeCategory]);
  const activeHits = useMemo(() => {
    if (!activeCategory) return [];
    return activeRecords.flatMap((record) =>
      (details[record.recordId]?.hits ?? [])
        .filter((hit) => hit.category === activeCategory)
        .map((hit) => ({ hit, recordName: record.relativePath || record.name, detail: details[record.recordId] })),
    );
  }, [activeCategory, activeRecords, details]);
  const batchBusy = busyHitId === "__batch__";
  const toAcceptCount = activeHits.filter(({ hit }) => hit.status !== "accepted").length;
  const toRejectCount = activeHits.filter(({ hit }) => hit.status !== "rejected").length;

  const groupedCategories = useMemo(() => {
    const categories = plan?.categories ?? [];
    return CATEGORY_GROUPS.map((group) => ({
      title: group.title,
      items: categories.filter((item) => group.ids.includes(item.id)),
    })).concat({
      title: "其他",
      items: categories.filter((item) => !CATEGORY_GROUPS.some((group) => group.ids.includes(item.id))),
    }).filter((group) => group.items.length > 0);
  }, [plan]);

  const predictedAccepted = plan?.categories.reduce((sum, item) => sum + (draftCategories.has(item.id) ? item.counts.accepted : 0), 0) ?? 0;
  const predictedPending = plan?.categories.reduce((sum, item) => sum + (draftCategories.has(item.id) ? item.counts.pending : 0), 0) ?? 0;
  const draftDirty = Boolean(plan && (draftCategories.size !== plan.categorySelection.length || plan.categorySelection.some((id) => !draftCategories.has(id))));

  const previewDetail = previewId ? details[previewId] : undefined;
  const pairedUnits = useMemo(() => {
    if (!preview) return [];
    const original = new Map((previewDetail?.units ?? []).map((unit) => [unit.id, unit]));
    const recordHits = previewDetail?.hits ?? [];
    return preview.units
      .filter((unit) => previewFilter === "all" || recordHits.some((hit) => hit.unitId === unit.id && hit.category === previewFilter))
      .map((unit) => ({ unit, original: original.get(unit.id)?.text }));
  }, [preview, previewDetail, previewFilter]);
  const previewCategoryOptions = (plan?.categories ?? []).filter((item) => item.counts.total > 0 || item.id === previewFilter);
  const currentRecord = plan?.records.find((record) => record.recordId === previewId) ?? null;
  const selectedCategoryList = plan ? plan.categories.filter((item) => item.selected) : [];
  const hitCategoryEnabled = (hit: Hit) => Boolean(hit.category && plan?.categories.find((item) => item.id === hit.category)?.selected);
  const undoEntry = undoStack[undoStack.length - 1];
  const redoEntry = redoStack[redoStack.length - 1];
  const historyLocked = historyBusy || Boolean(busyHitId) || savingCategories || exporting || importer.active;

  const renderDecision = (hit: Hit, compact = false) => {
    const accepted = hit.status === "accepted";
    const categoryEnabled = hitCategoryEnabled(hit);
    const busy = busyHitId === hit.id;
    const common = `btn btn-sm ${compact ? "v2-decision-sm" : ""}`;
    if (accepted && categoryEnabled) {
      return (
        <button type="button" className={`${common} btn-ghost v2-retain-button`} disabled={busy || batchBusy} onClick={() => void changeStatus(hit, "rejected")}>
          {busy ? <Icon name="loader" size={13} className="spin" /> : null} 保留原文
        </button>
      );
    }
    if (accepted && !categoryEnabled) {
      return (
        <button type="button" className={`${common} btn-ghost`} onClick={() => onStepChange("categories")}>类别已关闭 · 去选择</button>
      );
    }
    return (
      <div className="v2-decision-group">
        <button type="button" className={`${common} btn-primary`} disabled={busy || batchBusy} onClick={() => void changeStatus(hit, "accepted")}>
          {busy ? <Icon name="loader" size={13} className="spin" /> : <Icon name="check" size={13} />} {hit.status === "rejected" ? "恢复脱敏" : hit.status === "suggestion" ? "采纳建议" : "接受"}
        </button>
        {hit.status !== "rejected" && hit.status !== "suggestion" ? (
          <button type="button" className={`${common} btn-ghost v2-retain-button`} disabled={busy || batchBusy} onClick={() => void changeStatus(hit, "rejected")}>保留原文</button>
        ) : null}
      </div>
    );
  };

  return (
    <div className="v2-flow" data-testid="review-flow-v2">
      <section className="v2-intro">
        <div>
          <span className="v2-eyebrow"><Icon name="spark" size={14} /> 本地隐私审阅工作台</span>
          <h2>把敏感信息处理好，再放心交给 AI。</h2>
          <p>识别 → 选择类别 → 预览与导出。每一步都在这台设备上完成，系统会保留完整的审阅记录。</p>
        </div>
        <div className="v2-intro-stats" aria-label="项目概况">
          <div><strong>{plan?.summary.files ?? project.records.length}</strong><span>份文件</span></div>
          <div><strong>{plan?.summary.hits ?? 0}</strong><span>处识别</span></div>
          <div><strong>{plan?.summary.accepted ?? 0}</strong><span>已确认脱敏</span></div>
        </div>
      </section>

      <nav className="v2-stepper" aria-label="三步完成隐私脱敏">
        {STEP_DEFINITIONS.map((item) => {
          const active = step === item.id;
          const complete = step === "categories" ? item.id === "scan" : step === "preview" ? item.id !== "preview" : false;
          return (
            <button
              key={item.id}
              type="button"
              className={`v2-step ${active ? "is-active" : ""} ${complete ? "is-complete" : ""}`}
              aria-current={active ? "step" : undefined}
              onClick={() => onStepChange(item.id)}
              data-testid={`v2-step-${item.id}`}
            >
              <span className="v2-step-number">{complete ? <Icon name="check" size={16} /> : item.number}</span>
              <span className="v2-step-copy"><strong>{item.title}</strong><small>{item.caption}</small></span>
              <Icon name={item.icon} size={21} className="v2-step-icon" />
            </button>
          );
        })}
      </nav>

      {planError ? (
        <div className="v2-error-banner" role="alert">
          <Icon name="alert" size={18} />
          <div><strong>暂时无法读取审阅计划</strong><span>{planError}</span></div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => void refreshPlanSilently()}>重试</button>
        </div>
      ) : null}

      {plan && plan.summary.hits > 0 ? (
        <div className="v2-history-bar" role="group" aria-label="审阅撤销与重做">
          <div className="v2-history-copy">
            <Icon name="undo" size={16} />
            <div>
              <strong>审阅步骤可撤销</strong>
              <small>{undoEntry ? `上一步：${undoEntry.label}` : "每次接受、保留原文或批量操作都会保留本机可撤销记录。"}</small>
            </div>
            {undoStack.length > 0 ? <span className="v2-history-count">{undoStack.length}/{REVIEW_HISTORY_LIMIT}</span> : null}
          </div>
          <div className="v2-history-actions">
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              data-testid="v2-undo"
              disabled={!undoEntry || historyLocked}
              title={undoEntry ? `撤销：${undoEntry.label}` : "暂无可撤销的审阅操作"}
              onClick={() => void applyHistory("undo")}
            >
              {historyBusy ? <Icon name="loader" size={14} className="spin" /> : <Icon name="undo" size={14} />} 撤销
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              data-testid="v2-redo"
              disabled={!redoEntry || historyLocked}
              title={redoEntry ? `重做：${redoEntry.label}` : "暂无可重做的审阅操作"}
              onClick={() => void applyHistory("redo")}
            >
              <Icon name="redo" size={14} /> 重做
            </button>
          </div>
        </div>
      ) : null}

      {step === "scan" ? (
        <section className="v2-view" aria-label="识别与确认">
          <div className={`v2-import-bar ${dragging ? "is-dragging" : ""}`} onDragOver={(event) => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={onDropFiles}>
            <div className="v2-import-copy">
              <span className="v2-import-icon"><Icon name="upload" size={21} /></span>
              <div><strong>{project.records.length === 0 ? "导入文件，开始本地识别" : "继续添加要处理的文件"}</strong><span>可拖入多个文件或整个文件夹 · PDF、Office、文本、图片 · 单文件不超过 100MB</span></div>
            </div>
            <div className="v2-import-actions">
              <button type="button" className="btn btn-primary" disabled={importer.active || exporting} onClick={() => fileInputRef.current?.click()}>
                <Icon name="plus" size={15} /> {project.records.length === 0 ? "选择文件" : "添加文件"}
              </button>
              <button type="button" className="btn btn-ghost" disabled={importer.active || exporting} onClick={() => folderInputRef.current?.click()}>
                <Icon name="folder" size={15} /> 选择文件夹
              </button>
              <input ref={fileInputRef} type="file" multiple hidden onChange={(event) => { const files = Array.from(event.currentTarget.files ?? []); event.currentTarget.value = ""; acceptFiles(files); }} />
              <input
                ref={(node) => {
                  folderInputRef.current = node;
                  if (node) node.setAttribute("webkitdirectory", "");
                }}
                type="file"
                multiple
                hidden
                onChange={(event) => { const files = Array.from(event.currentTarget.files ?? []); event.currentTarget.value = ""; acceptFiles(files); }}
              />
            </div>
            {importer.active ? (
              <div className="v2-import-progress">
                <div className="v2-progress-copy"><span><Icon name="loader" size={14} className="spin" /> 正在导入 {importer.done}/{importer.total}：{importer.currentName}</span><strong>{Math.round(importer.progress * 100)}%</strong></div>
                <div className="v2-progress-track"><i style={{ width: `${Math.max(3, Math.round(importer.progress * 100))}%` }} /></div>
                <button type="button" className="btn btn-ghost btn-sm" onClick={onCancelImport}>取消导入</button>
              </div>
            ) : null}
            {!importer.active && (importer.errors.length > 0 || importer.cancelled || importer.duplicates > 0) ? (
              <div className="v2-import-report">
                {importer.cancelled ? <span>已取消导入，已完成的文件仍保留在项目中。</span> : null}
                {importer.duplicates > 0 ? <span>跳过 {importer.duplicates} 个重复文件。</span> : null}
                {importer.errors.map((item, index) => <span key={`${item.name}-${index}`} className="is-error">{item.name}：{item.message}</span>)}
              </div>
            ) : null}
          </div>

          {planLoading && !plan ? (
            <div className="v2-loading-card"><Icon name="loader" size={24} className="spin" /><strong>正在汇总识别结果…</strong><span>所有文本解析与敏感信息匹配均在本机完成。</span></div>
          ) : !plan ? null : project.records.length === 0 ? (
            <div className="v2-empty-state">
              <span className="v2-empty-icon"><Icon name="file" size={34} /></span>
              <h3>还没有文件需要检查</h3>
              <p>导入文件后，系统会自动识别人员、联系方式、金额、项目名称等敏感信息。你可以在下一步选择要处理的类别。</p>
              <button type="button" className="btn btn-primary" onClick={() => fileInputRef.current?.click()}><Icon name="upload" size={15} /> 选择文件开始</button>
            </div>
          ) : (
            <>
              <div className="v2-overview-row">
                <div className="v2-overview-chip"><span className="v2-dot is-accepted" /><span>已接受脱敏</span><strong>{plan.summary.accepted}</strong></div>
                <div className="v2-overview-chip"><span className="v2-dot is-pending" /><span>待确认</span><strong>{plan.summary.pending}</strong></div>
                <div className="v2-overview-chip"><span className="v2-dot is-retained" /><span>已保留原文</span><strong>{plan.summary.rejected}</strong></div>
                <div className="v2-overview-chip"><span className="v2-dot is-suggestion" /><span>建议复核</span><strong>{plan.summary.suggestions}</strong></div>
                <button type="button" className="v2-refresh-button" onClick={() => void refreshPlanSilently()} disabled={refreshing}><Icon name={refreshing ? "loader" : "refresh"} size={14} className={refreshing ? "spin" : ""} /> 刷新识别</button>
              </div>
              {plan.summary.warnings.length > 0 ? <BlockerList items={plan.summary.warnings} tone="warning" /> : null}
              {plan.summary.hits === 0 ? (
                <div className="v2-empty-state">
                  <span className="v2-empty-icon is-safe"><Icon name="shield" size={34} /></span>
                  <h3>暂未发现需要处理的信息</h3>
                  <p>你可以检查识别类别与识别规则，或直接进入结果预览核对原文；导出前仍会进行最终检查。</p>
                  <div className="v2-empty-actions"><button type="button" className="btn btn-ghost" onClick={() => onStepChange("categories")}>查看识别类别</button><button type="button" className="btn btn-primary" onClick={() => onStepChange("preview")}>进入结果预览 <Icon name="arrowRight" size={15} /></button></div>
                </div>
              ) : (
                <div className="v2-scan-grid">
                  <aside className="v2-cat-nav">
                    <div className="v2-panel-heading"><div><span className="v2-kicker">分类查看</span><h3>识别类别</h3></div><span className="v2-count-badge">{plan.categories.filter((item) => item.counts.total > 0).length}</span></div>
                    <div className="v2-cat-list">
                      {plan.categories.filter((item) => item.counts.total > 0).map((item) => (
                        <button key={item.id} type="button" className={`v2-cat-button ${activeCategory === item.id ? "is-active" : ""}`} onClick={() => setActiveCategory(item.id)}>
                          <span className={`v2-risk-dot risk-${item.riskHint}`} />
                          <span className="v2-cat-button-copy"><strong>{item.label}</strong><small title={categoryProgress(item)}>{categoryProgress(item)}</small></span>
                          <span className="v2-cat-count">{item.counts.total}</span>
                        </button>
                      ))}
                    </div>
                    <button type="button" className="v2-cat-manage" onClick={() => onStepChange("categories")}><Icon name="settings" size={14} /> 管理识别类别</button>
                  </aside>
                  <div className="v2-hits-panel">
                    {!activeCategory || !activeRecordCategory ? (
                      <div className="v2-empty-state is-compact"><h3>选择一个类别查看命中</h3><p>左侧列出了当前文件中发现的全部敏感信息类别。</p></div>
                    ) : (
                      <>
                        <div className="v2-hits-heading">
                          <div><span className="v2-kicker">逐项确认</span><h3>{activeRecordCategory.label} <span>{activeRecordCategory.counts.total} 处</span></h3><p>{activeRecordCategory.description}</p></div>
                          <div className="v2-hits-side">
                            <span className={`v2-status-pill ${activeRecordCategory.selected ? "is-safe" : "is-muted"}`}>{activeRecordCategory.selected ? "类别已选择" : "类别已关闭"}</span>
                            {activeRecordCategory.selected ? (
                              <div className="v2-batch-actions" role="group" aria-label={`${activeRecordCategory.label}批量审阅`}>
                                <button
                                  type="button"
                                  className="btn btn-ghost btn-sm v2-batch-accept"
                                  disabled={Boolean(busyHitId) || detailsLoading || toAcceptCount === 0}
                                  onClick={() => void batchReview("accepted")}
                                >
                                  {batchBusy ? <Icon name="loader" size={13} className="spin" /> : null}
                                  本类全部接受{toAcceptCount > 0 ? ` ${toAcceptCount}` : ""}
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-ghost btn-sm v2-batch-retain"
                                  disabled={Boolean(busyHitId) || detailsLoading || toRejectCount === 0}
                                  onClick={() => void batchReview("rejected")}
                                >
                                  本类全部保留{toRejectCount > 0 ? ` ${toRejectCount}` : ""}
                                </button>
                              </div>
                            ) : null}
                          </div>
                        </div>
                        {!activeRecordCategory.selected ? (
                          <div className="v2-inline-notice"><Icon name="info" size={15} /><span>这个类别当前不参与脱敏，以下命中不会被替换。</span><button type="button" className="btn btn-ghost btn-sm" onClick={() => onStepChange("categories")}>去开启</button></div>
                        ) : null}
                        {activeHits.length === 0 && !detailsLoading ? (
                          <div className="v2-empty-state is-compact"><h3>正在整理这一类的原文上下文…</h3><p>若长时间没有显示，请尝试刷新识别结果。</p></div>
                        ) : null}
                        {detailsLoading && activeHits.length === 0 ? <div className="v2-inline-loading"><Icon name="loader" size={17} className="spin" /> 正在载入原文上下文…</div> : null}
                        <div className="v2-hit-list">
                          {activeHits.map(({ hit, recordName, detail }) => (
                            <article key={hit.id} className={`v2-hit-card ${hit.status === "rejected" ? "is-retained" : ""}`}>
                              <div className="v2-hit-head">
                                <div className="v2-hit-title"><span className={`v2-status-pill ${statusTone(hit)}`}>{statusLabel(hit)}</span><strong>{hit.displayLabel}</strong><span className="v2-hit-meta">{confidenceText(hit)} · {sourceText(hit)}</span></div>
                                <span className="v2-hit-file"><Icon name="file" size={13} /> {recordName}</span>
                              </div>
                              <p className="v2-hit-context">{hitContext(hit, detail)}</p>
                              {hit.note ? <p className="v2-hit-note"><Icon name="edit" size={13} /> 备注：{hit.note}</p> : null}
                              {hit.evidence ? <p className="v2-hit-note"><Icon name="info" size={13} /> 依据：{hit.evidence}</p> : null}
                              <div className="v2-hit-footer">
                                {hit.effectiveMode ? <span className="v2-mode-chip">{modeName(hit.effectiveMode)}</span> : null}
                                <AliasEditor hit={hit} onSave={(alias) => saveAlias(hit, alias)} />
                                <div className="v2-hit-actions">{renderDecision(hit)}</div>
                              </div>
                            </article>
                          ))}
                        </div>
                      </>
                    )}
                  </div>
                </div>
              )}
              <div className="v2-bottom-actions"><span><Icon name="lock" size={14} /> 所有确认仅保存在本机项目</span><button type="button" className="btn btn-primary" onClick={() => onStepChange("categories")}>下一步：选择类别 <Icon name="arrowRight" size={15} /></button></div>
            </>
          )}
        </section>
      ) : null}

      {step === "categories" ? (
        <section className="v2-view" aria-label="类别选择">
          <div className="v2-section-heading">
            <div><span className="v2-kicker">第二步 · 类别选择</span><h2>选择要脱敏的类别</h2><p>勾选一个类别，所有文件中该类别的已接受命中都会一起开启或关闭。关闭类别不会丢失审阅记录，随时可以重新打开。</p></div>
            {plan ? <div className="v2-selection-badge"><strong>{draftCategories.size}</strong><span>已选类别</span></div> : null}
          </div>
          {planLoading && !plan ? <div className="v2-loading-card"><Icon name="loader" size={24} className="spin" /><strong>正在读取识别类别…</strong></div> : null}
          {plan ? (
            <>
              {plan.summary.blockers.filter((item) => item.code !== "PENDING_REVIEW" && item.code !== "CATEGORY_DISABLED").length > 0 ? <BlockerList items={plan.summary.blockers} tone="blocking" /> : null}
              {draftCategories.size === 0 ? <div className="v2-inline-notice"><Icon name="alert" size={15} /><span>当前没有选择任何类别。保存后不会替换任何识别项，导出的副本可能与原文相同。</span></div> : null}
              <div className="v2-category-groups">
                {groupedCategories.map((group) => (
                  <div key={group.title} className="v2-category-group">
                    <div className="v2-group-title"><h3>{group.title}</h3><span>{group.items.length} 类</span></div>
                    <div className="v2-category-grid">
                      {group.items.map((item) => <CategoryCard key={item.id} item={item} checked={draftCategories.has(item.id)} onToggle={(checked) => toggleDraft(item.id, checked)} onView={() => { setActiveCategory(item.id); onStepChange("scan"); }} />)}
                    </div>
                  </div>
                ))}
              </div>
              <div className="v2-save-bar">
                <div className="v2-save-summary"><span>按当前勾选，预计脱敏 <strong>{predictedAccepted}</strong> 项</span><span>待确认 <strong>{predictedPending}</strong> 项</span>{draftDirty ? <em>有未保存的更改</em> : <em className="is-saved"><Icon name="check" size={12} /> 已与保存结果同步</em>}</div>
                <div className="v2-save-actions">
                  <button type="button" className="btn btn-ghost btn-sm" disabled={draftCategories.size === 0 || savingCategories} onClick={() => setDraftCategories(new Set())}>全部关闭</button>
                  <button type="button" className="btn btn-ghost btn-sm" disabled={savingCategories || !plan || (draftCategories.size === plan.categories.length)} onClick={() => setDraftCategories(new Set(plan.categories.map((item) => item.id)))}>全选</button>
                  <button type="button" className="btn btn-ghost" disabled={savingCategories} onClick={() => onStepChange("scan")}><Icon name="chevronRight" size={15} className="flip-x" /> 返回确认</button>
                  <button type="button" className="btn btn-primary" disabled={savingCategories} onClick={() => void saveCategories(draftCategories)}>{savingCategories ? <Icon name="loader" size={15} className="spin" /> : <Icon name="check" size={15} />} 保存并进入结果预览</button>
                </div>
              </div>
            </>
          ) : null}
        </section>
      ) : null}

      {step === "preview" ? (
        <section className="v2-view" aria-label="结果预览与导出">
          <div className="v2-section-heading">
            <div><span className="v2-kicker">第三步 · 结果预览与导出</span><h2>最后看一眼，再交给 AI。</h2><p>左侧选择文件，中间并排查看原文与脱敏副本。发现某条不该脱敏？直接保留原文即可，系统会立即重新计算。</p></div>
            {plan && <span className={`v2-status-pill ${plan.summary.canExport ? "is-safe" : "is-warning"} v2-gate-pill`}><Icon name={plan.summary.canExport ? "shield" : "alert"} size={14} /> {plan.summary.canExport ? "导出前检查已通过" : "还有事项需要处理"}</span>}
          </div>
          {planLoading && !plan ? <div className="v2-loading-card"><Icon name="loader" size={24} className="spin" /><strong>正在检查脱敏计划…</strong></div> : null}
          {plan && project.records.length === 0 ? (
            <div className="v2-empty-state"><span className="v2-empty-icon"><Icon name="file" size={34} /></span><h3>没有可预览的文件</h3><p>请先回到第一步导入文件。</p><button type="button" className="btn btn-primary" onClick={() => onStepChange("scan")}>去导入文件</button></div>
          ) : plan ? (
            <>
              <div className="v2-preview-grid">
                <aside className="v2-file-list">
                  <div className="v2-panel-heading"><div><span className="v2-kicker">待导出文件</span><h3>{plan.records.length} 份文件</h3></div></div>
                  <div className="v2-file-items">
                    {plan.records.map((record) => (
                      <button key={record.recordId} type="button" className={`v2-file-button ${previewId === record.recordId ? "is-active" : ""}`} onClick={() => { setPreviewId(record.recordId); onSelectRecord(record.recordId); setPreviewFilter("all"); }}>
                        <span className="v2-file-glyph"><Icon name={record.format === "pdf" ? "filePdf" : record.format === "xlsx" || record.format === "csv" ? "fileSheet" : ["docx", "doc", "rtf"].includes(record.format) ? "fileDoc" : ["png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp", "gif"].includes(record.format) ? "image" : "file"} size={19} /></span>
                        <span className="v2-file-copy"><strong title={record.relativePath || record.name}>{record.name}</strong><small>{formatLabel(record.format)} · {formatBytes(record.size)} · {record.hits} 处识别</small><span className="v2-file-flags">{record.accepted > 0 ? <em className="is-safe">{record.accepted} 处脱敏</em> : null}{record.pendingIncluded > 0 ? <em className="is-warning">{record.pendingIncluded} 待确认</em> : null}{record.retained > 0 ? <em>{record.retained} 保留</em> : null}</span></span>
                        {previewId === record.recordId ? <Icon name="chevronRight" size={15} /> : null}
                      </button>
                    ))}
                  </div>
                  <div className="v2-file-footnote"><Icon name="shield" size={14} /><span>已选择 {selectedCategoryList.length} 个类别 · 关闭类别中的命中不会替换。</span></div>
                </aside>

                <div className="v2-preview-center">
                  {previewError ? <div className="v2-error-banner"><Icon name="alert" size={18} /><div><strong>预览没有生成</strong><span>{previewError}</span></div><button type="button" className="btn btn-ghost btn-sm" onClick={() => setPreviewTick((value) => value + 1)}>重试</button></div> : null}
                  {previewLoading && !preview ? <div className="v2-loading-card is-inset"><Icon name="loader" size={24} className="spin" /><strong>正在并排核对文本…</strong><span>预览不会写入文件，也不会修改原始文件。</span></div> : null}
                  {preview ? (
                    <div className="v2-preview-card">
                      <div className="v2-preview-card-head">
                        <div><span className="v2-kicker">当前文件</span><h3 title={currentRecord?.relativePath || previewId || undefined}>{currentRecord?.name ?? previewId}</h3></div>
                        <select aria-label="按识别类别筛选预览" value={previewFilter} onChange={(event) => setPreviewFilter(event.target.value)}>
                          <option value="all">全部类别</option>
                          {previewCategoryOptions.map((item) => <option key={item.id} value={item.id}>{item.label}（{item.counts.total}）</option>)}
                        </select>
                      </div>
                      <div className="v2-preview-stats">
                        <div><span>已替换</span><strong>{preview.summary.replaced}</strong><small>accept 且类别开启</small></div>
                        <div><span>保留原文</span><strong>{preview.summary.retained}</strong><small>未达到脱敏条件</small></div>
                        <div><span>随载体移除</span><strong>{preview.summary.removedWithCarrier}</strong><small>不进入脱敏副本</small></div>
                      </div>
                      {previewFilter !== "all" ? <div className="v2-inline-notice is-filter"><Icon name="filter" size={14} /><span>正在按类别查看：仅显示含该类命中的文本单元，左右仍为完整替换结果。</span><button type="button" className="btn btn-ghost btn-sm" onClick={() => setPreviewFilter("all")}>查看全部</button></div> : null}
                      <div className="v2-preview-legend"><span><del>红色删除线</del> = 原文中被替换的片段</span><span><ins>绿色高亮</ins> = 脱敏副本中写入的新内容</span></div>
                      <div className="v2-pair-list">
                        {pairedUnits.length === 0 ? <div className="v2-empty-state is-compact"><h3>这个类别在当前文件中没有可显示的文本单元</h3><p>嵌入对象可能随载体一起移除，或该类别只涉及未渲染区域。</p></div> : null}
                        {pairedUnits.slice(0, 160).map(({ unit, original }) => (
                          <div key={unit.id} className="v2-unit">
                            <div className="v2-unit-label"><span>{unit.label || unit.kind}</span><small>{unit.id}</small></div>
                            <PreviewPair original={original} unit={unit} />
                          </div>
                        ))}
                        {pairedUnits.length > 160 ? <div className="v2-truncated-note"><Icon name="info" size={14} /> 为保证预览流畅，这里显示前 160 个文本单元；完整内容以导出的脱敏副本为准。</div> : null}
                      </div>
                    </div>
                  ) : null}
                  {preview && previewDetail ? (
                    <div className="v2-adjust-card">
                      <div className="v2-panel-heading"><div><span className="v2-kicker">脱敏结果调整</span><h3>这一份文件里的敏感项</h3></div><span className="v2-count-badge">{previewDetail.hits.length}</span></div>
                      <p className="v2-adjust-tip">改动会立即同步到预览、类别统计与导出前检查。保留原文仅影响这一条命中；整个类别请在第二步关闭。</p>
                      <div className="v2-adjust-list">
                        {previewDetail.hits.map((hit) => (
                          <div key={hit.id} className="v2-adjust-row">
                            <div className="v2-adjust-hit"><span className={`v2-status-pill ${statusTone(hit)}`}>{statusLabel(hit)}</span><span className="v2-adjust-label">{hit.displayLabel}</span><code title={hit.value}>{hit.value.length > 26 ? `${hit.value.slice(0, 24)}…` : hit.value}</code></div>
                            <div className="v2-adjust-actions">{renderDecision(hit, true)}</div>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </div>

                <aside className="v2-export-panel">
                  <div className="v2-panel-heading"><div><span className="v2-kicker">导出前检查</span><h3>{plan.summary.canExport ? "可以导出" : "还不能导出"}</h3></div><span className={`v2-shield-mark ${plan.summary.canExport ? "is-ready" : ""}`}><Icon name={plan.summary.canExport ? "shield" : "alert"} size={23} /></span></div>
                  <div className="v2-check-summary">
                    <div><span>已接受脱敏</span><strong>{plan.summary.accepted}</strong></div>
                    <div><span>待确认（需处理）</span><strong className={plan.summary.pending > 0 ? "is-warning" : ""}>{plan.summary.pending}</strong></div>
                    <div><span>建议复核</span><strong>{plan.summary.suggestions}</strong></div>
                    <div><span>已保留原文</span><strong>{plan.summary.rejected}</strong></div>
                  </div>
                  {plan.summary.blockers.length > 0 ? <BlockerList items={plan.summary.blockers} tone="blocking" /> : null}
                  {plan.summary.blockers.length === 0 ? <div className="v2-ready-note"><Icon name="checkCircle" size={17} /><div><strong>导出前检查通过</strong><span>待确认已处理，识别覆盖状态符合导出要求。生成后还会再次校验脱敏副本。</span></div></div> : null}
                  {plan.summary.warnings.length > 0 ? <BlockerList items={plan.summary.warnings} tone="warning" /> : null}
                  {currentRecord ? <CoverageNote coverage={currentRecord.coverage} /> : null}
                  <dl className="v2-export-facts">
                    <div><dt>类别选择</dt><dd>{plan.summary.selectedCategories}/{plan.summary.totalCategories} 类已开启</dd></div>
                    <div><dt>文件数量</dt><dd>{plan.summary.files} 份</dd></div>
                    <div><dt>脱敏方式</dt><dd>沿用每条命中已确认的方式</dd></div>
                  </dl>
                  <button type="button" className="btn btn-primary v2-export-button" disabled={!plan.summary.canExport || exporting} onClick={() => void runExport()}>
                    {exporting ? <Icon name="loader" size={17} className="spin" /> : <Icon name="download" size={17} />} {exporting ? "正在生成脱敏副本…" : "导出脱敏副本"}
                  </button>
                  <p className="v2-export-hint"><Icon name="lock" size={13} /> 原始文件保持不变。脱敏副本与本机映射表分开保存，映射表请留在本机。</p>
                </aside>
              </div>

              {exportResult ? (
                <div className="v2-export-result" data-testid="v2-export-result">
                  <div className="v2-export-result-head">
                    <span className="v2-result-check"><Icon name={exportResult.report?.safeForExternalAI ? "shield" : "alert"} size={25} /></span>
                    <div><span className="v2-kicker">导出完成</span><h3>{exportResult.report?.shareLabel ?? "脱敏副本已生成"}</h3><p>{exportResult.report ? (exportResult.report.safeForExternalAI ? "映射表只保存在本机；可直接使用下方的脱敏副本文件夹。" : "本次导出仍有风险提示，请先人工复核后再决定是否外发。") : "可打开导出与还原页面查看文件。"}</p></div>
                    <button type="button" className="btn btn-ghost" onClick={onOpenHandoff}>查看导出与还原 <Icon name="arrowRight" size={15} /></button>
                  </div>
                  <div className="v2-export-result-grid">
                    <div><span>脱敏副本目录</span><code title={exportResult.redactedDirectory}>{exportResult.redactedDirectory}</code></div>
                    <div><span>已导出文件</span><strong>{exportResult.files.length} 份</strong></div>
                    <div><span>最终替换</span><strong>{exportResult.report?.totals.replaced ?? "—"} 处</strong></div>
                    <div><span>本机映射实体</span><strong>{exportResult.entityCount} 个</strong></div>
                    {exportResult.report?.verification ? <div><span>导出后复检</span><strong className={exportResult.report.verification.status === "passed" ? "is-safe" : "is-warning"}>{exportResult.report.verification.status === "passed" ? "通过" : "需复核"}</strong></div> : null}
                  </div>
                </div>
              ) : null}

              <div className="v2-bottom-actions"><span><Icon name="shield" size={14} /> 导出后如发现问题，可回到本页保留原文并重新导出</span><button type="button" className="btn btn-ghost" onClick={() => onStepChange("categories")}><Icon name="layers" size={15} /> 返回类别选择</button></div>
            </>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}

function importingActive(importer: ImportState): boolean {
  return Boolean(importer.active);
}

function modeName(mode: string): string {
  if (mode === "alias") return "代号替换";
  if (mode === "partial") return "部分遮蔽";
  if (mode === "full") return "完全遮盖";
  if (mode === "blank") return "直接删除";
  return mode;
}

function CategoryCard({ item, checked, onToggle, onView }: { item: ReviewCategory; checked: boolean; onToggle: (checked: boolean) => void; onView: () => void }) {
  const offWouldDisable = checked && item.counts.accepted > 0;
  return (
    <article className={`v2-category-card ${checked ? "is-checked" : ""}`}>
      <div className="v2-category-card-top">
        <label className="v2-check-wrap">
          <input type="checkbox" checked={checked} onChange={(event) => onToggle(event.target.checked)} />
          <span className="v2-custom-check"><Icon name="check" size={13} /></span>
          <span className="v2-category-card-title"><strong>{item.label}</strong><small>{item.description}</small></span>
        </label>
        <span className={`v2-risk-tag risk-${item.riskHint}`}>{item.riskHint === "high" ? "高优先" : item.riskHint === "medium" ? "建议关注" : "辅助识别"}</span>
      </div>
      <div className="v2-category-card-bottom">
        <div className="v2-category-metrics"><span><b>{item.counts.total}</b> 处识别</span>{item.counts.pending > 0 ? <span className="is-warning"><b>{item.counts.pending}</b> 待确认</span> : null}{offWouldDisable ? <span className="is-muted">关闭后 {item.counts.accepted} 处不会脱敏</span> : null}{item.counts.total === 0 ? <span className="is-muted">当前未命中</span> : null}</div>
        {item.counts.total > 0 ? <button type="button" className="v2-view-hits-link" onClick={onView}>查看命中 <Icon name="arrowRight" size={13} /></button> : null}
      </div>
    </article>
  );
}
