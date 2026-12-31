import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  addManualHit,
  cancelExportTask,
  createProject,
  establishSession,
  getExportTask,
  getProject,
  getRecord,
  listProjects,
  listExportTasks,
  retryExportTask,
  setHitAccepted,
  setHitNote,
  startExportTask,
  updateEntityAlias,
  updateEntityMode,
  updateExportOptions,
  updateHitMode,
  updateKeywords,
  updateProjectMode,
  updateRules,
  uploadRecord,
} from "./api";
import { BrandMark } from "./components/BrandMark";
import { HandoffWorkspace } from "./components/HandoffWorkspace";
import { Icon, type IconName } from "./components/Icons";
import { ReviewFlowV2 } from "./components/ReviewFlowV2";
import { ReviewWorkspace } from "./components/ReviewWorkspace";
import { RulesWorkspace } from "./components/RulesWorkspace";
import { Sidebar } from "./components/Sidebar";
import { formatLongDate, isSupportedFile } from "./format";
import type {
  ExportTaskSnapshot,
  ExportResult,
  Hit,
  ImportError,
  ImportState,
  MainTab,
  Project,
  ProjectSummary,
  RedactionMode,
  RecordDetail,
  RulesConfig,
} from "./types";

const MAX_FILE_SIZE = 100 * 1024 * 1024;
const EMPTY_IMPORT: ImportState = {
  active: false,
  total: 0,
  done: 0,
  currentName: "",
  progress: 0,
  added: 0,
  duplicates: 0,
  cancelled: false,
  errors: [],
};

interface ToastItem {
  id: number;
  kind: "success" | "error" | "info";
  message: string;
}

function modeLabel(mode: RedactionMode): string {
  return { alias: "代号替换", partial: "部分遮蔽", full: "完全遮盖", blank: "直接删除" }[mode];
}

function summaryOf(project: Project): ProjectSummary {
  return {
    id: project.id,
    name: project.name,
    createdAt: project.createdAt,
    revision: project.revision,
    stats: project.stats,
  };
}

function upsertSummary(previous: ProjectSummary[], project: Project): ProjectSummary[] {
  const fresh = summaryOf(project);
  const existing = previous.find((item) => item.id === project.id);
  if (existing && existing.revision > project.revision) return previous;
  const next = existing
    ? previous.map((item) => (item.id === project.id ? fresh : item))
    : [fresh, ...previous];
  return [...next].sort((a, b) => b.createdAt.localeCompare(a.createdAt));
}

function messageOf(error: unknown, fallback: string): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

function relativePathFor(file: File): string {
  const candidate = (file as File & { webkitRelativePath?: string }).webkitRelativePath;
  return candidate && candidate.length > 0 ? candidate : file.name;
}

function WelcomeScreen({ onCreate }: { onCreate: (name?: string) => Promise<boolean> }) {
  const [name, setName] = useState("");
  const [creating, setCreating] = useState(false);

  const submit = async () => {
    if (creating) return;
    setCreating(true);
    await onCreate(name.trim() || undefined);
    setCreating(false);
  };

  return (
    <div className="welcome-screen">
      <section className="welcome-hero">
        <div className="welcome-copy">
          <span className="eyebrow">本地优先 · 文档隐私工作台</span>
          <h2>
            让敏感信息，
            <br />
            留在该留的地方。
          </h2>
          <p>
            把要交给 AI 的 PDF、DOCX、XLSX 放在本机。隐文先找出敏感信息，由你确认再替换成代号；
            需要读回复时，再用私密映射表把代号换回原值。
          </p>
          <form
            className="welcome-create-form"
            onSubmit={(event) => {
              event.preventDefault();
              void submit();
            }}
          >
            <label htmlFor="welcome-project-name">创建一个脱敏项目</label>
            <div className="welcome-create-row">
              <input
                id="welcome-project-name"
                data-testid="welcome-project-name"
                value={name}
                maxLength={80}
                placeholder="项目名称，例如：供应链协议审阅"
                disabled={creating}
                onChange={(event) => setName(event.target.value)}
              />
              <button
                type="submit"
                className="btn btn-primary btn-large"
                disabled={creating}
                data-testid="welcome-create-button"
              >
                {creating ? <Icon name="loader" size={17} className="spin" /> : <Icon name="plus" size={17} />}
                {creating ? "正在创建…" : "创建并开始"}
              </button>
            </div>
            <p>名称留空时，会自动生成带日期的项目名。每个项目拥有独立的词典与代号。</p>
          </form>
          <div className="welcome-trust-row">
            <span>
              <Icon name="lock" size={14} /> 文件只在本机解析
            </span>
            <span>
              <Icon name="shield" size={14} /> 无账号 · 无云端 API
            </span>
            <span>
              <Icon name="key" size={14} /> 映射表由你保管
            </span>
          </div>
        </div>
        <div className="welcome-visual" aria-hidden="true">
          <div className="visual-halo halo-one" />
          <div className="visual-halo halo-two" />
          <div className="visual-paper paper-back">
            <span className="vp-tag">PDF</span>
            <i style={{ width: "46%" }} />
            <i style={{ width: "84%" }} />
            <i style={{ width: "72%" }} />
            <i style={{ width: "90%" }} />
            <i style={{ width: "62%" }} />
          </div>
          <div className="visual-paper paper-front">
            <span className="vp-tag teal">DOCX</span>
            <strong>项目情况说明</strong>
            <p>
              请联系 <mark>138****8000</mark>
              <br />
              资料发送至 <mark className="teal">〈邮箱1〉</mark>
            </p>
            <div className="vp-line" />
            <div className="vp-line short" />
            <div className="vp-lock">
              <Icon name="key" size={16} />
              <span>
                守好映射表
                <small>alias-map.json</small>
              </span>
            </div>
          </div>
          <div className="visual-chip chip-top">
            <span className="chip-dot" /> 仅本地处理
          </div>
          <div className="visual-chip chip-bottom">
            <Icon name="checkCircle" size={14} /> 4 处已确认脱敏
          </div>
        </div>
      </section>

      <section className="welcome-steps">
        <div className="welcome-step">
          <span className="welcome-step-no">01</span>
          <span className="welcome-step-icon">
            <Icon name="upload" size={21} />
          </span>
          <h3>导入文件</h3>
          <p>单个文件、批量文件或整个文件夹。原件只读，不做修改。</p>
          <div className="welcome-tags">
            <span>PDF</span>
            <span>DOCX</span>
            <span>XLSX</span>
          </div>
        </div>
        <div className="welcome-step">
          <span className="welcome-step-no">02</span>
          <span className="welcome-step-icon">
            <Icon name="scan" size={21} />
          </span>
          <h3>识别与校对</h3>
          <p>手机号、身份证号、邮箱、银行卡号自动候选，遗漏内容随手拖选补标。</p>
          <div className="welcome-tags">
            <span>正则规则</span>
            <span>关键词词典</span>
            <span>人工确认</span>
          </div>
        </div>
        <div className="welcome-step">
          <span className="welcome-step-no">03</span>
          <span className="welcome-step-icon">
            <Icon name="shield" size={21} />
          </span>
          <h3>导出与还原</h3>
          <p>生成脱敏副本和私密 JSON 映射表；外部 AI 返回的代号可一键还原。</p>
          <div className="welcome-tags">
            <span>原样脱敏副本</span>
            <span>私密映射</span>
            <span>代号还原</span>
          </div>
        </div>
      </section>
    </div>
  );
}

function BootScreen({
  state,
  error,
}: {
  state: "checking" | "error";
  error: string;
}) {
  return (
    <div className="boot-screen">
      <div className="boot-card">
        <BrandMark size={56} />
        <h1>隐文</h1>
        <p className="boot-tagline">离线文档脱敏工作台</p>
        {state === "checking" ? (
          <div className="boot-loading" role="status">
            <Icon name="loader" size={17} className="spin" /> 正在连接本机服务…
          </div>
        ) : (
          <>
            <p className="boot-error" role="alert">
              {error || "未能连接到本机服务。"}
            </p>
            <button type="button" className="btn btn-primary" onClick={() => window.location.reload()}>
              <Icon name="refresh" size={16} /> 重新连接
            </button>
            <p className="boot-help">
              请确认启动器窗口仍在运行。若刚重启过服务，请回到启动窗口重新打开隐文，或再次运行一键启动命令。
            </p>
          </>
        )}
        <div className="boot-foot">
          <Icon name="lock" size={13} /> 零云端 · 零遥测 · 仅本机
        </div>
      </div>
    </div>
  );
}

function App() {
  const [sessionState, setSessionState] = useState<"checking" | "ready" | "error">("checking");
  const [bootError, setBootError] = useState("");
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [project, setProject] = useState<Project | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [detail, setDetail] = useState<RecordDetail | null>(null);
  const [selectedRecordId, setSelectedRecordId] = useState<string | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [tab, setTab] = useState<MainTab>("scan");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [importState, setImportState] = useState<ImportState>(EMPTY_IMPORT);
  const [pendingHitIds, setPendingHitIds] = useState<Set<string>>(new Set());
  const [exporting, setExporting] = useState(false);
  const [exportTask, setExportTask] = useState<ExportTaskSnapshot | null>(null);
  const [exportTasks, setExportTasks] = useState<ExportTaskSnapshot[]>([]);
  const [latestExportResult, setLatestExportResult] = useState<ExportResult | null>(null);
  const [creatingProject, setCreatingProject] = useState(false);
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const activeIdRef = useRef<string | null>(null);
  const selectedRecordRef = useRef<string | null>(null);
  const projectRevisionRef = useRef<number>(-1);
  const detailSeqRef = useRef(0);
  const projectOpenSeqRef = useRef(0);
  const exportTaskIdRef = useRef<string | null>(null);
  const importControllerRef = useRef<AbortController | null>(null);
  const importingRef = useRef(false);
  const exportingRef = useRef(false);
  const creatingRef = useRef(false);
  const bootStartedRef = useRef(false);
  const toastSeqRef = useRef(0);
  const headerFileRef = useRef<HTMLInputElement>(null);
  const headerFolderRef = useRef<HTMLInputElement>(null);
  const taskListSeqRef = useRef(0);

  const notify = (message: string, kind: ToastItem["kind"] = "info") => {
    const id = ++toastSeqRef.current;
    setToasts((current) => [...current.slice(-3), { id, kind, message }]);
    window.setTimeout(() => {
      setToasts((current) => current.filter((item) => item.id !== id));
    }, 5200);
  };

  const reportError = (error: unknown, fallback: string, silent = false): string => {
    const message = messageOf(error, fallback);
    if (error instanceof ApiError && error.status === 401) {
      setBootError("本地会话已失效。请回到启动窗口重新打开隐文，或再次运行一键启动命令。");
      setSessionState("error");
      return message;
    }
    if (!silent) notify(message, "error");
    return message;
  };

  const replaceProject = (incoming: Project) => {
    setProjects((previous) => upsertSummary(previous, incoming));
    if (activeIdRef.current !== incoming.id) return;
    if (incoming.revision >= projectRevisionRef.current) {
      projectRevisionRef.current = incoming.revision;
      setProject(incoming);
    }
  };

  async function fetchDetail(projectId: string, recordId: string, silent = false) {
    const seq = ++detailSeqRef.current;
    if (!silent) {
      setDetail(null);
      setDetailLoading(true);
    }
    try {
      const next = await getRecord(projectId, recordId);
      if (
        seq !== detailSeqRef.current ||
        activeIdRef.current !== projectId ||
        selectedRecordRef.current !== recordId
      ) {
        return;
      }
      setDetail(next);
    } catch (error) {
      if (seq !== detailSeqRef.current) return;
      reportError(error, "读取文档预览失败，请重新选择文件");
      if (!silent) setDetail(null);
    } finally {
      if (seq === detailSeqRef.current) setDetailLoading(false);
    }
  }

  const activateProject = (incoming: Project, preferredRecordId?: string | null): string | null => {
    const previousRecord = selectedRecordRef.current;
    const recordId =
      preferredRecordId !== undefined
        ? preferredRecordId
        : previousRecord && incoming.records.some((record) => record.recordId === previousRecord)
          ? previousRecord
          : incoming.records[0]?.recordId ?? null;
    activeIdRef.current = incoming.id;
    projectRevisionRef.current = incoming.revision;
    selectedRecordRef.current = recordId;
    setProject(incoming);
    setActiveId(incoming.id);
    setSelectedRecordId(recordId);
    setDetail(null);
    setDetailLoading(Boolean(recordId));
    setPendingHitIds(new Set());
    setProjects((previous) => upsertSummary(previous, incoming));
    return recordId;
  };

  useEffect(() => {
    if (bootStartedRef.current) return;
    bootStartedRef.current = true;
    let cancelled = false;
    void (async () => {
      try {
        await establishSession();
        const listing = await listProjects();
        if (cancelled) return;
        setProjects(listing.projects);
        setSessionState("ready");
        if (listing.projects.length > 0) {
          const first = await getProject(listing.projects[0].id);
          if (cancelled) return;
          // 未指定优先文件时回到项目首份材料；null 表示明确不选中任何文件。
          const rid = activateProject(first);
          setTab("scan");
          if (rid) void fetchDetail(first.id, rid);
        }
      } catch (error) {
        if (cancelled) return;
        setBootError(messageOf(error, "本机服务暂时没有响应。"));
        setSessionState("error");
      }
    })();
    return () => {
      cancelled = true;
    };
    // 仅首次挂载时建立会话；其他操作通过显式回调驱动。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    headerFolderRef.current?.setAttribute("webkitdirectory", "");
    headerFolderRef.current?.setAttribute("directory", "");
  }, [sessionState, Boolean(project)]);

  useEffect(() => {
    if (sessionState !== "ready") return;
    void refreshExportTasks();
    // 会话就绪后恢复本机后台任务；进度轮询在任务结束后自行停止。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionState]);

  const openProject = async (id: string) => {
    if (importingRef.current || exportingRef.current || creatingRef.current) {
      setSidebarOpen(false);
      return;
    }
    const seq = ++projectOpenSeqRef.current;
    try {
      const opened = await getProject(id);
      if (seq !== projectOpenSeqRef.current) return;
      const rid = activateProject(opened);
      setTab("scan");
      setSidebarOpen(false);
      if (rid) await fetchDetail(opened.id, rid);
    } catch (error) {
      if (seq === projectOpenSeqRef.current) reportError(error, "读取项目失败，请稍后重试");
    }
  };

  const handleCreate = async (name?: string): Promise<boolean> => {
    if (creatingRef.current || importingRef.current) return false;
    creatingRef.current = true;
    setCreatingProject(true);
    ++projectOpenSeqRef.current;
    try {
      const created = await createProject(name);
      selectedRecordRef.current = null;
      activateProject(created, null);
      setTab("scan");
      setSidebarOpen(false);
      notify(`项目「${created.name}」已创建，可以开始导入文件。`, "success");
      return true;
    } catch (error) {
      reportError(error, "新建项目未完成，请稍后重试");
      return false;
    } finally {
      creatingRef.current = false;
      setCreatingProject(false);
    }
  };

  const selectRecord = (recordId: string) => {
    const pid = activeIdRef.current;
    if (!pid || selectedRecordRef.current === recordId) return;
    selectedRecordRef.current = recordId;
    setSelectedRecordId(recordId);
    void fetchDetail(pid, recordId);
  };

  const handleToggleHit = async (hitId: string, accepted: boolean): Promise<boolean> => {
    const pid = activeIdRef.current;
    const rid = selectedRecordRef.current;
    if (!pid || !rid) return false;
    setPendingHitIds((previous) => new Set(previous).add(hitId));
    setDetail((previous) =>
      previous && previous.record.recordId === rid
        ? {
            ...previous,
            hits: previous.hits.map((hit) =>
              hit.id === hitId ? { ...hit, accepted, status: accepted ? "accepted" : "rejected" } : hit,
            ),
          }
        : previous,
    );
    try {
      const updated = await setHitAccepted(pid, hitId, accepted);
      replaceProject(updated);
      return true;
    } catch (error) {
      setDetail((previous) =>
        previous && activeIdRef.current === pid && previous.record.recordId === rid
          ? {
              ...previous,
              hits: previous.hits.map((hit) =>
                hit.id === hitId
                  ? { ...hit, accepted: !accepted, status: !accepted ? "accepted" : "rejected" }
                  : hit,
              ),
            }
          : previous,
      );
      reportError(error, "更新脱敏状态失败，已恢复原状态");
      return false;
    } finally {
      setPendingHitIds((previous) => {
        const next = new Set(previous);
        next.delete(hitId);
        return next;
      });
    }
  };

  const handleAddManual = async (draft: {
    unitId: string;
    start: number;
    end: number;
    alias?: string;
  }): Promise<Hit | null> => {
    const pid = activeIdRef.current;
    const rid = selectedRecordRef.current;
    if (!pid || !rid) return null;
    try {
      const updatedDetail = await addManualHit(pid, rid, draft);
      if (activeIdRef.current !== pid || selectedRecordRef.current !== rid) return null;
      detailSeqRef.current += 1;
      setDetail(updatedDetail);
      setDetailLoading(false);
      const created =
        updatedDetail.hits.find(
          (hit) =>
            hit.manual &&
            hit.unitId === draft.unitId &&
            hit.start === draft.start &&
            hit.end === draft.end,
        ) ?? null;
      try {
        const freshProject = await getProject(pid);
        replaceProject(freshProject);
      } catch (error) {
        reportError(error, "手动补标已添加，但项目统计刷新失败；重新打开项目即可同步");
      }
      return created;
    } catch (error) {
      reportError(error, "手动补标未添加");
      return null;
    }
  };

  const handleSaveAlias = async (
    entityId: string,
    alias: string,
  ): Promise<{ ok: boolean; error?: string }> => {
    const pid = activeIdRef.current;
    if (!pid) return { ok: false, error: "项目尚未打开" };
    try {
      const updated = await updateEntityAlias(pid, entityId, alias);
      replaceProject(updated);
      if (activeIdRef.current === pid) {
        const entity = updated.entities.find((item) => item.entityId === entityId);
        if (entity) {
          setDetail((previous) =>
            previous
              ? {
                  ...previous,
                  entities: previous.entities.map((item) =>
                    item.entityId === entityId ? entity : item,
                  ),
                  hits: previous.hits.map((hit) =>
                    hit.entityId === entityId
                      ? { ...hit, alias: entity.alias, displayLabel: entity.displayLabel }
                      : hit,
                  ),
                }
              : previous,
          );
        }
      }
      return { ok: true };
    } catch (error) {
      const message = reportError(error, "代号保存失败", true);
      return { ok: false, error: message };
    }
  };

  const handleChangeProjectMode = async (mode: RedactionMode) => {
    const pid = activeIdRef.current;
    if (!pid) return;
    try {
      const updated = await updateProjectMode(pid, mode);
      replaceProject(updated);
      const rid = selectedRecordRef.current;
      if (rid) await fetchDetail(pid, rid, true);
      notify(`项目默认脱敏模式已切换为「${modeLabel(mode)}」。`, "success");
    } catch (error) {
      reportError(error, "默认脱敏模式保存失败");
    }
  };

  const handleEntityMode = async (entityId: string, mode: RedactionMode | null) => {
    const pid = activeIdRef.current;
    if (!pid) return;
    try {
      const updated = await updateEntityMode(pid, entityId, mode);
      replaceProject(updated);
      const rid = selectedRecordRef.current;
      if (rid) await fetchDetail(pid, rid, true);
    } catch (error) {
      reportError(error, "实体的脱敏模式保存失败");
    }
  };

  const handleHitMode = async (hitId: string, mode: RedactionMode | null) => {
    const pid = activeIdRef.current;
    const rid = selectedRecordRef.current;
    if (!pid || !rid) return;
    try {
      const updated = await updateHitMode(pid, hitId, mode);
      if (activeIdRef.current === pid && selectedRecordRef.current === rid) setDetail(updated);
      replaceProject(await getProject(pid));
    } catch (error) {
      reportError(error, "命中的脱敏模式保存失败");
    }
  };

  const handleHitNote = async (hitId: string, note: string): Promise<boolean> => {
    const pid = activeIdRef.current;
    const rid = selectedRecordRef.current;
    if (!pid || !rid) return false;
    try {
      const updated = await setHitNote(pid, hitId, note);
      if (activeIdRef.current === pid && selectedRecordRef.current === rid) setDetail(updated);
      replaceProject(await getProject(pid));
      return true;
    } catch (error) {
      reportError(error, "批注保存失败");
      return false;
    }
  };

  const handleSaveRules = async (
    rules: RulesConfig,
  ): Promise<{ ok: boolean; error?: string; project?: Project }> => {
    const pid = activeIdRef.current;
    if (!pid) return { ok: false, error: "项目尚未打开" };
    try {
      const updated = await updateRules(pid, rules);
      replaceProject(updated);
      const rid = selectedRecordRef.current;
      if (rid) await fetchDetail(pid, rid, true);
      return { ok: true, project: updated };
    } catch (error) {
      return { ok: false, error: reportError(error, "规则配置保存失败", true) };
    }
  };

  const handleRulesetChanged = async (updated: Project) => {
    replaceProject(updated);
    const rid = selectedRecordRef.current;
    if (rid && updated.records.some((record) => record.recordId === rid)) {
      await fetchDetail(updated.id, rid, true);
    } else if (rid) {
      selectedRecordRef.current = null;
      setSelectedRecordId(null);
      setDetail(null);
    }
  };

  const handleSaveKeywords = async (
    keywords: string[],
  ): Promise<{ ok: boolean; error?: string; keywords?: string[] }> => {
    const pid = activeIdRef.current;
    if (!pid) return { ok: false, error: "项目尚未打开" };
    try {
      const updated = await updateKeywords(pid, keywords);
      replaceProject(updated);
      const rid = selectedRecordRef.current;
      if (rid && updated.records.some((record) => record.recordId === rid)) {
        await fetchDetail(pid, rid, true);
      } else if (rid) {
        selectedRecordRef.current = null;
        setSelectedRecordId(null);
        setDetail(null);
      }
      return { ok: true, keywords: updated.keywords };
    } catch (error) {
      const message = reportError(error, "关键词保存失败", true);
      return { ok: false, error: message };
    }
  };

  const refreshExportTasks = async (autoResume = true) => {
    const seq = ++taskListSeqRef.current;
    try {
      const listing = await listExportTasks();
      if (seq !== taskListSeqRef.current) return;
      setExportTasks(listing.tasks);
      const active = listing.tasks.find((task) => task.status === "queued" || task.status === "running" || task.status === "cancelling");
      if (autoResume && active && !exportingRef.current) {
        const pid = active.projectId ?? activeIdRef.current;
        if (pid) void pollExportTask(active, pid);
      }
    } catch (error) {
      if (seq === taskListSeqRef.current && error instanceof ApiError && error.status === 401) reportError(error, "读取后台任务失败");
    }
  };

  const pollExportTask = async (initial: ExportTaskSnapshot, projectId: string): Promise<ExportResult | null> => {
    exportingRef.current = true;
    exportTaskIdRef.current = initial.taskId;
    setExporting(true);
    setExportTask(initial);
    let task = initial;
    let transientFailures = 0;
    try {
      while (task.status === "queued" || task.status === "running" || task.status === "cancelling") {
        await new Promise<void>((resolve) => window.setTimeout(resolve, 300));
        try {
          task = await getExportTask(task.taskId);
          transientFailures = 0;
          setExportTask(task);
        } catch (error) {
          if (error instanceof ApiError && error.status === 401) throw error;
          transientFailures += 1;
          if (transientFailures >= 4) throw error;
        }
      }
      if (task.status === "succeeded" && task.result) {
        const result = task.result;
        setLatestExportResult(result);
        setProjects((previous) => upsertSummary(previous, result.project));
        if (projectId === activeIdRef.current) {
          if (result.project.revision >= projectRevisionRef.current) {
            projectRevisionRef.current = result.project.revision;
            setProject(result.project);
          }
          notify(`已生成 ${result.files.length} 份脱敏副本和私密映射表。`, "success");
        } else {
          notify("另一项目的后台导出已完成，结果已保存在本机。", "success");
        }
        return result;
      }
      if (task.status === "cancelled") {
        if (projectId === activeIdRef.current) notify("已取消导出；临时副本已清理，未发布新版本。", "info");
      } else if (task.status !== "succeeded") {
        reportError(
          new ApiError(task.error?.message ?? "导出未完成，请检查文件状态后重试", task.error?.code, task.error?.statusCode),
          "导出未完成，请检查文件状态后重试",
          projectId !== activeIdRef.current,
        );
      }
      return null;
    } catch (error) {
      reportError(error, "导出任务状态查询中断，可在后台任务列表刷新或重试");
      return null;
    } finally {
      if (exportTaskIdRef.current === initial.taskId) {
        exportTaskIdRef.current = null;
        exportingRef.current = false;
        setExporting(false);
        setExportTask(null);
      }
      void refreshExportTasks();
    }
  };

  const handleExport = async (navigate = false): Promise<ExportResult | null> => {
    const pid = activeIdRef.current;
    if (!pid || exportingRef.current) return null;
    if (importingRef.current) {
      notify("请先等待导入完成或取消导入。", "info");
      return null;
    }
    exportingRef.current = true;
    setExporting(true);
    setLatestExportResult(null);
    try {
      const task = await startExportTask(pid);
      if (navigate) setTab("handoff");
      return await pollExportTask(task, pid);
    } catch (error) {
      reportError(error, "导出任务未启动，请检查文件状态后重试");
      exportingRef.current = false;
      setExporting(false);
      void refreshExportTasks();
      return null;
    }
  };

  const handleRetryExport = async (taskId: string): Promise<ExportResult | null> => {
    if (exportingRef.current) {
      notify("当前已有后台导出任务，请等待其结束。", "info");
      return null;
    }
    exportingRef.current = true;
    setExporting(true);
    setLatestExportResult(null);
    try {
      const task = await retryExportTask(taskId);
      const pid = task.projectId ?? activeIdRef.current;
      if (!pid) throw new ApiError("任务缺少所属项目", "TASK_INVALID", 409);
      void refreshExportTasks();
      return await pollExportTask(task, pid);
    } catch (error) {
      reportError(error, "重试导出失败，请检查本机任务状态");
      exportingRef.current = false;
      setExporting(false);
      void refreshExportTasks();
      return null;
    }
  };

  const handleCancelExport = async () => {
    const taskId = exportTaskIdRef.current;
    if (!taskId) return;
    try {
      const state = await cancelExportTask(taskId);
      setExportTask(state);
      setExportTasks((current) => current.map((item) => (item.taskId === taskId ? state : item)));
      notify("已请求取消；将在当前文件处理完成后的检查点停止并清理临时文件。", "info");
    } catch (error) {
      reportError(error, "取消请求未送达本机服务，请稍后重试");
    }
  };

  const exportFromHeader = () => {
    if (importingRef.current) {
      notify("请先等待导入完成或取消导入。", "info");
      return;
    }
    if (tab !== "preview") {
      setTab("preview");
      return;
    }
    void handleExport(false);
  };

  const startImport = async (picked: File[]) => {
    const pid = activeIdRef.current;
    if (!pid || importingRef.current) return;
    if (picked.length === 0) return;
    if (exportingRef.current) {
      notify("正在导出，请稍候再导入。", "info");
      return;
    }
    importingRef.current = true;
    const controller = new AbortController();
    importControllerRef.current = controller;

    const skipped: ImportError[] = [];
    const valid: { file: File; rel: string }[] = [];
    for (const file of picked) {
      const rel = relativePathFor(file);
      if (!isSupportedFile(file.name)) {
        skipped.push({ name: rel, message: "仅支持 PDF、DOCX、XLSX、TXT、MD、CSV，以及可由本机 Office 转换的 DOC、RTF、XLS、PPT、PPTX 文件" });
        continue;
      }
      if (file.size > MAX_FILE_SIZE) {
        skipped.push({ name: rel, message: "文件超过 100 MB 上限" });
        continue;
      }
      valid.push({ file, rel });
    }
    valid.sort((a, b) => a.rel.localeCompare(b.rel, "zh-CN"));
    const topFolder = valid[0]?.rel.includes("/") ? valid[0].rel.split("/")[0] : "";
    const stripFolder = (rel: string) => (topFolder && rel.startsWith(`${topFolder}/`) ? rel.slice(topFolder.length + 1) : rel);
    const total = valid.length;
    let processed = 0;
    let added = 0;
    let duplicates = 0;
    let latestProject: Project | null = null;
    let firstNewId: string | null = null;
    const errors: ImportError[] = [...skipped];

    if (total === 0) {
      importingRef.current = false;
      importControllerRef.current = null;
      const onlySkipped: ImportState = {
        ...EMPTY_IMPORT,
        total: picked.length,
        errors,
      };
      setImportState(onlySkipped);
      notify(skipped[0]?.message ?? "没有可导入的文件", "error");
      return;
    }

    setImportState({
      active: true,
      total,
      done: 0,
      currentName: stripFolder(valid[0].rel),
      progress: 0,
      added: 0,
      duplicates: 0,
      cancelled: false,
      errors: [...errors],
    });

    try {
      for (const item of valid) {
        if (controller.signal.aborted) break;
        const displayName = stripFolder(item.rel);
        setImportState((previous) => ({
          ...previous,
          currentName: displayName,
          progress: 0,
          done: processed,
          added,
          duplicates,
          errors: [...errors],
        }));
        try {
          const result = await uploadRecord(pid, item.file, displayName, {
            signal: controller.signal,
            onProgress: (fraction) => {
              if (!controller.signal.aborted) {
                setImportState((previous) =>
                  previous.active ? { ...previous, progress: fraction, currentName: displayName } : previous,
                );
              }
            },
          });
          processed += 1;
          if (result.duplicate) duplicates += 1;
          else {
            added += 1;
            if (!firstNewId) firstNewId = result.recordId;
          }
          latestProject = result.project;
          replaceProject(result.project);
        } catch (error) {
          if (controller.signal.aborted || (error instanceof ApiError && error.code === "CANCELLED")) break;
          processed += 1;
          errors.push({ name: displayName, message: messageOf(error, "文件导入失败") });
          if (error instanceof ApiError && error.status === 401) {
            reportError(error, "本地会话已失效，请从启动窗口重新打开隐文", true);
            break;
          }
        }
        setImportState((previous) => ({
          ...previous,
          done: processed,
          added,
          duplicates,
          errors: [...errors],
          progress: 0,
        }));
      }
    } finally {
      const cancelled = controller.signal.aborted;
      importingRef.current = false;
      importControllerRef.current = null;
      setImportState({
        active: false,
        total,
        done: processed,
        currentName: "",
        progress: 0,
        added,
        duplicates,
        cancelled,
        errors,
      });
      if (latestProject && activeIdRef.current === pid) {
        const fresh = latestProject as Project;
        const current = selectedRecordRef.current;
        let rid: string | null = null;
        if (current && fresh.records.some((record) => record.recordId === current)) rid = current;
        else if (firstNewId) rid = firstNewId;
        else if (fresh.records.length > 0) rid = fresh.records[0].recordId;
        if (rid) {
          selectedRecordRef.current = rid;
          setSelectedRecordId(rid);
          await fetchDetail(pid, rid, current === rid);
        } else {
          detailSeqRef.current += 1;
          setDetail(null);
          setDetailLoading(false);
        }
      }
      if (cancelled) {
        notify("已取消导入；当前文件之后的内容未处理。", "info");
      } else if (errors.length > 0) {
        notify(
          `导入完成：新增 ${added}，重复 ${duplicates}，失败 ${errors.length}。可在文件面板查看原因。`,
          added > 0 ? "info" : "error",
        );
      } else if (added > 0 || duplicates > 0) {
        notify(`导入完成：新增 ${added}，重复 ${duplicates}。`, "success");
      }
    }
  };

  const cancelImport = () => {
    importControllerRef.current?.abort();
  };

  if (sessionState !== "ready") {
    return <BootScreen state={sessionState} error={bootError} />;
  }

  const busy = importState.active || exporting || creatingProject;
  const headerBusy = importState.active;
  const tabItems: { id: MainTab; label: string; icon: IconName; badge?: number; badgeClass?: string }[] = [
    {
      id: "scan",
      label: "识别与确认",
      icon: "scan",
      badge: project && project.stats.hits > 0 ? project.stats.hits : undefined,
    },
    { id: "categories", label: "类别选择", icon: "layers" },
    { id: "preview", label: "结果预览与导出", icon: "shield" },
  ];

  return (
    <div className="app-shell">
      <Sidebar
        projects={projects}
        activeId={activeId}
        disabled={busy}
        mobileOpen={sidebarOpen}
        onCloseMobile={() => setSidebarOpen(false)}
        onOpen={(id) => void openProject(id)}
        onCreate={handleCreate}
      />

      <div className="app-main">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="mobile-menu-button"
              aria-label="打开项目侧栏"
              onClick={() => setSidebarOpen(true)}
            >
              <Icon name="menu" size={20} />
            </button>
            {project ? (
              <div className="topbar-title">
                <div className="project-breadcrumb">
                  <span>项目</span>
                  <Icon name="chevronRight" size={12} />
                  <span className="local-chip">LOCAL</span>
                  <span className="breadcrumb-date">{formatLongDate(project.createdAt)}</span>
                </div>
                <div className="project-title-row">
                  <h1 data-testid="project-title">{project.name}</h1>
                  <span className="saved-pill">
                    <i /> 本地已保存
                  </span>
                </div>
              </div>
            ) : (
              <div className="topbar-title">
                <div className="project-breadcrumb">
                  <span>本地工作区</span>
                  <Icon name="chevronRight" size={12} />
                  <span className="local-chip">LOCAL</span>
                </div>
                <div className="project-title-row">
                  <h1>我的项目</h1>
                </div>
              </div>
            )}
          </div>
          {project && (
            <div className="topbar-actions">
              <button
                type="button"
                className="btn btn-ghost topbar-import"
                onClick={() => headerFileRef.current?.click()}
                disabled={headerBusy}
                data-testid="header-import-button"
              >
                <Icon name="plus" size={16} /> 导入文件
              </button>
              <button
                type="button"
                className="btn btn-primary topbar-export"
                onClick={() => void exportFromHeader()}
                disabled={headerBusy || exporting}
                data-testid="export-button"
              >
                {exporting ? (
                  <Icon name="loader" size={16} className="spin" />
                ) : (
                  <Icon name="download" size={16} />
                )}
                {exporting ? "正在导出…" : "导出脱敏副本"}
              </button>
            </div>
          )}
        </header>

        {project && (
          <nav className="workspace-tabs" aria-label="工作区导航">
            <div className="tabs-list" role="tablist">
              {tabItems.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={tab === item.id}
                  className={`workspace-tab ${tab === item.id ? "is-active" : ""}`}
                  onClick={() => {
                    if (!headerBusy) setTab(item.id);
                  }}
                  disabled={headerBusy}
                  data-testid={`tab-${item.id}`}
                >
                  <Icon name={item.icon} size={17} />
                  <span>{item.label}</span>
                  {item.badge !== undefined && (
                    <span className={`tab-badge ${item.badgeClass ?? ""}`}>{item.badge}</span>
                  )}
                </button>
              ))}
            </div>
            <div className="tabs-right-notes">
              <details className="v2-advanced-menu">
                <summary>高级工具 <Icon name="chevronDown" size={12} /></summary>
                <div className="v2-advanced-popover">
                  <button type="button" className={tab === "review" ? "is-active" : ""} onClick={() => setTab("review")}><Icon name="edit" size={14} /><span><strong>高级审阅</strong><small>按文件逐条精修、模式与备注</small></span></button>
                  <button type="button" className={tab === "handoff" ? "is-active" : ""} onClick={() => setTab("handoff")}><Icon name="download" size={14} /><span><strong>导出与还原</strong><small>查看历史导出、还原映射与任务</small></span></button>
                  <button type="button" className={tab === "rules" ? "is-active" : ""} onClick={() => setTab("rules")}><Icon name="book" size={14} /><span><strong>识别规则</strong><small>项目关键词、自定义规则与版本</small></span></button>
                </div>
              </details>
              <span className="tabs-local-note">
                <Icon name="lock" size={13} /> 数据仅保存在此设备
              </span>
            </div>
          </nav>
        )}

        <main className="workspace-main">
          {!project ? (
            <WelcomeScreen onCreate={handleCreate} />
          ) : tab === "scan" || tab === "categories" || tab === "preview" ? (
            <ReviewFlowV2
              key={project.id}
              project={project}
              step={tab}
              selectedRecordId={selectedRecordId}
              importer={importState}
              exporting={exporting}
              recentExportResult={latestExportResult}
              onImportFiles={startImport}
              onCancelImport={cancelImport}
              onRefresh={replaceProject}
              onExport={() => handleExport(false)}
              onStepChange={setTab}
              onSelectRecord={selectRecord}
              onOpenHandoff={() => setTab("handoff")}
              notify={notify}
            />
          ) : tab === "review" ? (
            <ReviewWorkspace
              project={project}
              detail={detail}
              selectedRecordId={selectedRecordId}
              detailLoading={detailLoading}
              importState={importState}
              pendingHitIds={pendingHitIds}
              exporting={exporting}
              onSelectRecord={selectRecord}
              onImportFiles={(files) => void startImport(files)}
              onCancelImport={cancelImport}
              onToggleHit={handleToggleHit}
              onAddManual={handleAddManual}
              onSaveAlias={handleSaveAlias}
              onProjectMode={handleChangeProjectMode}
              onEntityMode={handleEntityMode}
              onHitMode={handleHitMode}
              onSaveHitNote={handleHitNote}
              onGoHandoff={() => setTab("handoff")}
              onExport={() => void handleExport(true)}
              notify={notify}
            />
          ) : tab === "handoff" ? (
            <HandoffWorkspace
              project={project}
              exporting={exporting}
              exportTask={exportTask?.projectId === project.id ? exportTask : null}
              exportTasks={exportTasks.filter((task) => task.projectId === project.id)}
              onCancelExport={() => void handleCancelExport()}
              onExport={() => handleExport(false)}
              onEmbeddedMediaPolicyChange={async (policy) => {
                const pid = activeIdRef.current;
                if (!pid) return;
                try {
                  replaceProject(await updateExportOptions(pid, policy));
                  notify(
                    policy === "redact"
                      ? "DOCX / PPTX 内嵌位图已切换为原位像素擦除；其他媒体仍按安全策略移除。"
                      : "DOCX / PPTX 内嵌位图已切换为随载体移除。",
                    "success",
                  );
                } catch (error) {
                  reportError(error, "内嵌位图处理策略保存失败");
                }
              }}
              onRetryExport={handleRetryExport}
              onGoReview={() => setTab("scan")}
            />
          ) : (
            <RulesWorkspace project={project} onSave={handleSaveKeywords} onSaveRules={handleSaveRules} onRulesetChanged={handleRulesetChanged} />
          )}
        </main>
      </div>

      <input
        ref={headerFileRef}
        type="file"
        multiple
                  accept=".pdf,.docx,.xlsx,.txt,.md,.csv,.png,.jpg,.jpeg,.bmp,.tif,.tiff,.webp,.gif,.doc,.rtf,.xls,.ppt,.pptx"
        className="visually-hidden-input"
        data-testid="header-file-input"
        onChange={(event) => {
          const files = Array.from(event.target.files ?? []);
          event.target.value = "";
          if (files.length) void startImport(files);
        }}
      />
      <input
        ref={headerFolderRef}
        type="file"
        multiple
        className="visually-hidden-input"
        data-testid="header-folder-input"
        onChange={(event) => {
          const files = Array.from(event.target.files ?? []);
          event.target.value = "";
          if (files.length) void startImport(files);
        }}
      />

      <div className="toast-stack" aria-live="polite">
        {toasts.map((toast) => (
          <div key={toast.id} className={`toast toast-${toast.kind}`} role={toast.kind === "error" ? "alert" : "status"} data-testid="toast">
            <span className="toast-icon">
              <Icon
                name={toast.kind === "success" ? "checkCircle" : toast.kind === "error" ? "alert" : "info"}
                size={17}
              />
            </span>
            <span className="toast-message">{toast.message}</span>
            <button
              type="button"
              className="toast-close"
              aria-label="关闭提示"
              onClick={() => setToasts((current) => current.filter((item) => item.id !== toast.id))}
            >
              <Icon name="close" size={14} />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

export default App;
