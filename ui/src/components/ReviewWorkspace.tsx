import { useEffect, useMemo, useRef, useState, type DragEvent, type KeyboardEvent, type ReactNode } from "react";
import type {
  EntityView,
  Hit,
  ImportState,
  Project,
  RedactionPreview,
  RedactionMode,
  RecordDetail,
  SupportedFormat,
  Unit,
} from "../types";
import { getRecordRedactedPreview } from "../api";
import { formatBytes, formatLabel, sourceLabel, utf16ToCodePointOffset } from "../format";
import { Icon, type IconName } from "./Icons";
import { LayoutPreview } from "./LayoutPreview";

interface ManualDraft {
  unitId: string;
  start: number;
  end: number;
  value: string;
  alias: string;
}

interface ReviewWorkspaceProps {
  project: Project;
  detail: RecordDetail | null;
  selectedRecordId: string | null;
  detailLoading: boolean;
  importState: ImportState;
  pendingHitIds: Set<string>;
  exporting: boolean;
  onSelectRecord: (recordId: string) => void;
  onImportFiles: (files: File[]) => void;
  onCancelImport: () => void;
  onToggleHit: (hitId: string, accepted: boolean) => Promise<boolean>;
  onAddManual: (draft: { unitId: string; start: number; end: number; alias?: string }) => Promise<Hit | null>;
  onSaveAlias: (entityId: string, alias: string) => Promise<{ ok: boolean; error?: string }>;
  onProjectMode: (mode: RedactionMode) => Promise<void>;
  onEntityMode: (entityId: string, mode: RedactionMode | null) => Promise<void>;
  onHitMode: (hitId: string, mode: RedactionMode | null) => Promise<void>;
  onSaveHitNote: (hitId: string, note: string) => Promise<boolean>;
  onGoHandoff: () => void;
  onExport: () => void;
  notify: (message: string, kind?: "success" | "error" | "info") => void;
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

const MODES: { id: RedactionMode; label: string; hint: string }[] = [
  { id: "alias", label: "代号替换", hint: "可逆，适合外部 AI 协作" },
  { id: "partial", label: "部分遮蔽", hint: "保留首尾，不可还原" },
  { id: "full", label: "完全遮盖", hint: "等长掩码，不可还原" },
  { id: "blank", label: "直接删除", hint: "移除文字，不可还原" },
];

function renderUnitContent(unit: Unit, hits: Hit[], activeHitId: string | null): ReactNode {
  const chars = Array.from(unit.text);
  if (hits.length === 0) return unit.text;
  const nodes: ReactNode[] = [];
  let cursor = 0;
  for (const hit of hits) {
    if (hit.start < cursor || hit.end > chars.length || hit.end <= hit.start) continue;
    if (hit.start > cursor) nodes.push(chars.slice(cursor, hit.start).join(""));
    nodes.push(
      <mark
        key={hit.id}
        data-hit-id={hit.id}
        className={[
          "hit-mark",
          hit.accepted ? "is-accepted" : "is-rejected",
          hit.manual ? "is-manual" : "",
          activeHitId === hit.id ? "is-active" : "",
        ].join(" ")}
        title={`${hit.displayLabel} · ${hit.accepted ? "已采用脱敏" : "保留原文"}`}
        onClick={(event) => {
          event.stopPropagation();
          const card = document.querySelector<HTMLElement>(`[data-hit-card="${CSS.escape(hit.id)}"]`);
          card?.click();
        }}
      >
        {chars.slice(hit.start, hit.end).join("")}
      </mark>,
    );
    cursor = hit.end;
  }
  if (cursor < chars.length) nodes.push(chars.slice(cursor).join(""));
  return nodes;
}

function HitNoteEditor({
  hitId,
  note,
  onSave,
}: {
  hitId: string;
  note: string;
  onSave: (hitId: string, note: string) => Promise<boolean>;
}) {
  const [value, setValue] = useState(note);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setValue(note);
  }, [note]);

  const commit = async () => {
    if (saving) return;
    const next = value.trim();
    if (next.length > 300) {
      setError("批注最多 300 个字符");
      return;
    }
    if (next === note) {
      setValue(note);
      setError("");
      return;
    }
    setSaving(true);
    setError("");
    const ok = await onSave(hitId, next);
    setSaving(false);
    if (!ok) setError("批注保存失败，请重试");
  };

  return (
    <details className="hit-note-editor" onClick={(event) => event.stopPropagation()}>
      <summary>
        <Icon name="edit" size={12} />
        <span>{note ? "审阅批注" : "添加审阅批注"}</span>
        {note && <em title={note}>{note}</em>}
      </summary>
      <div className="hit-note-body">
        <label htmlFor={`hit-note-${hitId}`}>本机审阅备注（最多 300 字符）</label>
        <textarea
          id={`hit-note-${hitId}`}
          data-testid={`hit-note-${hitId}`}
          value={value}
          rows={2}
          maxLength={300}
          placeholder="例如：已与业务确认，仅对本次对外副本脱敏。"
          onChange={(event) => {
            setValue(event.target.value);
            if (error) setError("");
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.preventDefault();
              setValue(note);
              setError("");
            } else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
              event.preventDefault();
              void commit();
            }
          }}
          aria-invalid={Boolean(error)}
        />
        <div className="hit-note-actions">
          <small>仅加密保存在本机项目，不写入导出副本、代号映射或审计明文。</small>
          {saving ? (
            <span aria-label="正在保存批注"><Icon name="loader" size={13} className="spin" /></span>
          ) : value.trim() !== note ? (
            <button
              type="button"
              className="btn btn-quiet btn-small"
              data-testid={`hit-note-save-${hitId}`}
              onClick={() => void commit()}
            >
              保存批注
            </button>
          ) : null}
        </div>
        {error && <p role="alert">{error}</p>}
      </div>
    </details>
  );
}

function AliasEditor({
  entityId,
  alias,
  onSave,
}: {
  entityId: string;
  alias: string;
  onSave: (entityId: string, alias: string) => Promise<{ ok: boolean; error?: string }>;
}) {
  const [value, setValue] = useState(alias);
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!editing) {
      setValue(alias);
      setError("");
    }
  }, [alias, editing]);

  const commit = async () => {
    if (saving) return;
    const next = value.trim();
    if (!next) {
      setError("代号不能为空");
      return;
    }
    if (next.length > 64) {
      setError("代号最多 64 个字符");
      return;
    }
    if (next === alias) {
      setValue(alias);
      setEditing(false);
      setError("");
      return;
    }
    setSaving(true);
    setError("");
    const result = await onSave(entityId, next);
    setSaving(false);
    if (result.ok) {
      setEditing(false);
    } else {
      setError(result.error || "代号保存失败");
    }
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter") {
      event.preventDefault();
      void commit();
    } else if (event.key === "Escape") {
      event.preventDefault();
      setValue(alias);
      setEditing(false);
      setError("");
    }
  };

  return (
    <div className="alias-editor" onClick={(event) => event.stopPropagation()}>
      <div className="alias-label-row">
        <label htmlFor={`alias-${entityId}`}>
          <Icon name="key" size={13} /> 替换代号
        </label>
        <span>项目内统一</span>
      </div>
      <div className={`alias-field ${editing ? "is-editing" : ""} ${error ? "has-error" : ""}`}>
        <input
          id={`alias-${entityId}`}
          data-testid={`alias-input-${entityId}`}
          value={value}
          spellCheck={false}
          maxLength={72}
          onFocus={() => setEditing(true)}
          onChange={(event) => {
            setValue(event.target.value);
            if (error) setError("");
          }}
          onKeyDown={onKeyDown}
          onBlur={() => {
            if (saving) return;
            if (value.trim() !== alias) void commit();
            else {
              setValue(alias);
              setEditing(false);
              setError("");
            }
          }}
          aria-label="替换代号"
          aria-invalid={Boolean(error)}
        />
        {saving ? (
          <span className="alias-saving" aria-label="正在保存">
            <Icon name="loader" size={15} className="spin" />
          </span>
        ) : value.trim() !== alias ? (
          <button
            type="button"
            className="alias-save"
            data-testid={`alias-save-${entityId}`}
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => void commit()}
          >
            保存
          </button>
        ) : (
          <span className="alias-lock">
            <Icon name="edit" size={14} />
          </span>
        )}
      </div>
      {error ? (
        <p className="alias-error" role="alert">
          {error}
        </p>
      ) : (
        <p className="alias-hint">修改后，同一实体的所有出现位置会一起更新。</p>
      )}
    </div>
  );
}

export function ReviewWorkspace({
  project,
  detail,
  selectedRecordId,
  detailLoading,
  importState,
  pendingHitIds,
  exporting,
  onSelectRecord,
  onImportFiles,
  onCancelImport,
  onToggleHit,
  onAddManual,
  onSaveAlias,
  onProjectMode,
  onEntityMode,
  onHitMode,
  onSaveHitNote,
  onGoHandoff,
  onExport,
  notify,
}: ReviewWorkspaceProps) {
  const [activeHitId, setActiveHitId] = useState<string | null>(null);
  const [hitFilter, setHitFilter] = useState<"all" | "auto" | "manual" | "accepted" | "rejected">("all");
  const [manualDraft, setManualDraft] = useState<ManualDraft | null>(null);
  const [manualError, setManualError] = useState("");
  const [addingManual, setAddingManual] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [contentMode, setContentMode] = useState<"text" | "compare" | "layout">("text");
  const [redactedPreview, setRedactedPreview] = useState<RedactionPreview | null>(null);
  const [compareLoading, setCompareLoading] = useState(false);
  const [compareError, setCompareError] = useState("");
  const [compareReloadKey, setCompareReloadKey] = useState(0);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const folderInputRef = useRef<HTMLInputElement>(null);
  const dragDepth = useRef(0);

  useEffect(() => {
    folderInputRef.current?.setAttribute("webkitdirectory", "");
    folderInputRef.current?.setAttribute("directory", "");
  }, []);

  useEffect(() => {
    setActiveHitId(null);
    setHitFilter("all");
    setManualDraft(null);
    setManualError("");
    setContentMode("text");
    setRedactedPreview(null);
    setCompareError("");
    setCompareLoading(false);
  }, [selectedRecordId]);

  useEffect(() => {
    if (contentMode !== "compare" || !detail) return;
    let cancelled = false;
    setCompareLoading(true);
    setCompareError("");
    setRedactedPreview(null);
    void getRecordRedactedPreview(project.id, detail.record.recordId)
      .then((preview) => {
        if (cancelled) return;
        setRedactedPreview(preview);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setCompareError(error instanceof Error && error.message ? error.message : "读取脱敏后预览失败，请稍后重试");
      })
      .finally(() => {
        if (!cancelled) setCompareLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [contentMode, detail, project.id, project.revision, compareReloadKey]);

  const hitsByUnit = useMemo(() => {
    const map = new Map<string, Hit[]>();
    if (!detail) return map;
    for (const hit of detail.hits) {
      const list = map.get(hit.unitId) ?? [];
      list.push(hit);
      map.set(hit.unitId, list);
    }
    for (const list of map.values()) list.sort((a, b) => a.start - b.start);
    return map;
  }, [detail]);

  const filteredHits = useMemo(() => {
    if (!detail) return [];
    if (hitFilter === "manual") return detail.hits.filter((hit) => hit.manual);
    if (hitFilter === "auto") return detail.hits.filter((hit) => !hit.manual);
    if (hitFilter === "accepted") return detail.hits.filter((hit) => hit.accepted);
    if (hitFilter === "rejected") return detail.hits.filter((hit) => !hit.accepted);
    return detail.hits;
  }, [detail, hitFilter]);

  const acceptedCount = detail?.hits.filter((hit) => hit.accepted).length ?? 0;
  const totalHits = detail?.hits.length ?? 0;
  const manualCount = detail?.hits.filter((hit) => hit.manual).length ?? 0;
  const hasFiles = project.records.length > 0;
  const defaultMode: RedactionMode = project.modeDefault ?? "alias";
  const entityById = new Map(project.entities.map((entity) => [entity.entityId, entity]));
  const entityMode = (hit: Hit): RedactionMode =>
    hit.mode ?? (hit.entityId ? entityById.get(hit.entityId)?.mode : null) ?? defaultMode;

  const chooseFiles = () => fileInputRef.current?.click();
  const chooseFolder = () => folderInputRef.current?.click();

  const focusHit = (id: string, from: "mark" | "card") => {
    setActiveHitId(id);
    window.requestAnimationFrame(() => {
      if (from === "mark") {
        document.querySelector<HTMLElement>(`[data-hit-card="${CSS.escape(id)}"]`)?.scrollIntoView({
          block: "nearest",
          behavior: "smooth",
        });
      } else {
        document.querySelector<HTMLElement>(`[data-hit-id="${CSS.escape(id)}"]`)?.scrollIntoView({
          block: "center",
          behavior: "smooth",
        });
      }
    });
  };

  const captureSelection = () => {
    if (!detail) return;
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed || selection.rangeCount === 0) return;
    const range = selection.getRangeAt(0);
    const selectedText = range.toString();
    if (!selectedText.trim()) return;
    const elementFor = (node: Node | null): HTMLElement | null => {
      if (!node) return null;
      const el = node.nodeType === Node.TEXT_NODE ? node.parentElement : (node as HTMLElement);
      return el?.closest<HTMLElement>("[data-unit-body]") ?? null;
    };
    const startEl = elementFor(range.startContainer);
    const endEl = elementFor(range.endContainer);
    if (!startEl || startEl !== endEl) {
      notify("请在同一段落、页面或单元格内拖选需要补标的内容", "info");
      return;
    }
    const unitId = startEl.dataset.unitId;
    const unit = detail.units.find((item) => item.id === unitId);
    if (!unitId || !unit) return;
    const prefix = document.createRange();
    prefix.selectNodeContents(startEl);
    prefix.setEnd(range.startContainer, range.startOffset);
    const throughEnd = document.createRange();
    throughEnd.selectNodeContents(startEl);
    throughEnd.setEnd(range.endContainer, range.endOffset);
    const startU16 = prefix.toString().length;
    const endU16 = throughEnd.toString().length;
    const start = utf16ToCodePointOffset(unit.text, startU16);
    const end = utf16ToCodePointOffset(unit.text, endU16);
    if (end <= start) return;
    const selectedChars = Array.from(unit.text).slice(start, end).join("");
    if (!selectedChars.trim()) {
      setManualError("选区只包含空白字符，请重新选择");
      return;
    }
    const overlap = detail.hits.some(
      (hit) => hit.manual && hit.unitId === unitId && start < hit.end && hit.start < end,
    );
    if (overlap) {
      setManualError("该范围与已有手动补标重叠。可先在右侧取消原补标，再重新选取。");
      return;
    }
    selection.removeAllRanges();
    setManualError("");
    setManualDraft({ unitId, start, end, value: selectedChars, alias: "" });
    window.requestAnimationFrame(() => {
      document.querySelector<HTMLInputElement>('[data-testid="manual-alias"]')?.focus();
    });
  };

  const confirmManual = async () => {
    if (!manualDraft || addingManual) return;
    setAddingManual(true);
    setManualError("");
    const hit = await onAddManual({
      unitId: manualDraft.unitId,
      start: manualDraft.start,
      end: manualDraft.end,
      alias: manualDraft.alias.trim() || undefined,
    });
    setAddingManual(false);
    if (hit) {
      setManualDraft(null);
      setHitFilter("all");
      setActiveHitId(hit.id);
      window.requestAnimationFrame(() => {
        document.querySelector<HTMLElement>(`[data-hit-card="${CSS.escape(hit.id)}"]`)?.scrollIntoView({
          block: "nearest",
          behavior: "smooth",
        });
      });
    }
  };

  const toggleHitSafe = async (hit: Hit) => {
    const ok = await onToggleHit(hit.id, !hit.accepted);
    if (ok && hit.id === activeHitId) {
      // 保持当前高亮，便于连续校对。
      setActiveHitId(hit.id);
    }
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    dragDepth.current = 0;
    setDragActive(false);
    if (importState.active) return;
    const files = Array.from(event.dataTransfer.files ?? []);
    if (files.length > 0) onImportFiles(files);
  };

  const onDragEnter = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    if (importState.active) return;
    dragDepth.current += 1;
    setDragActive(true);
  };

  const onDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    dragDepth.current -= 1;
    if (dragDepth.current <= 0) {
      dragDepth.current = 0;
      setDragActive(false);
    }
  };

  const importInputs = (
    <>
      <input
        ref={fileInputRef}
        type="file"
        multiple
        accept=".pdf,.docx,.xlsx,.txt,.md,.csv,.doc,.rtf,.xls,.ppt,.pptx"
        className="visually-hidden-input"
        data-testid="file-input"
        onChange={(event) => {
          const files = Array.from(event.target.files ?? []);
          event.target.value = "";
          if (files.length) onImportFiles(files);
        }}
      />
      <input
        ref={folderInputRef}
        type="file"
        multiple
        className="visually-hidden-input"
        data-testid="folder-input"
        onChange={(event) => {
          const files = Array.from(event.target.files ?? []);
          event.target.value = "";
          if (files.length) onImportFiles(files);
        }}
      />
    </>
  );

  const importProgress = importState.active ? (
    <section className="import-progress-card" aria-live="polite" data-testid="import-progress">
      <div className="import-progress-icon">
        <Icon name="scan" size={20} />
      </div>
      <div className="import-progress-body">
        <div className="import-progress-title">
          <strong>正在本地解析并识别敏感信息</strong>
          <span>
            第 {Math.min(importState.done + 1, importState.total)} / {importState.total} 个
          </span>
        </div>
        <p title={importState.currentName}>{importState.currentName || "准备读取文件…"}</p>
        <div className="progress-track">
          <span
            style={{
              width: `${Math.max(
                2,
                ((importState.done + (importState.active ? importState.progress : 0)) / Math.max(1, importState.total)) * 100,
              )}%`,
            }}
          />
        </div>
      </div>
      <button type="button" className="btn btn-quiet btn-small" onClick={onCancelImport}>
        取消
      </button>
    </section>
  ) : null;

  if (!hasFiles) {
    return (
      <div
        className={`review-workspace ${dragActive ? "is-dragging" : ""}`}
        onDragEnter={onDragEnter}
        onDragOver={(event) => event.preventDefault()}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
      >
        {importInputs}
        {importProgress}
        {!importState.active && importState.errors.length > 0 && (
          <section className="empty-import-errors" role="alert" data-testid="import-errors">
            <Icon name="alert" size={17} />
            <div>
              <strong>有 {importState.errors.length} 个文件未导入</strong>
              {importState.errors.slice(0, 4).map((item) => (
                <p key={`${item.name}-${item.message}`}>
                  <b>{item.name}</b>：{item.message}
                </p>
              ))}
              {importState.errors.length > 4 && <p>其余 {importState.errors.length - 4} 项失败，请分批重试。</p>}
            </div>
          </section>
        )}
        <section className="empty-import-card">
          <div className="empty-orbit" aria-hidden="true">
            <span className="orbit-ring ring-one" />
            <span className="orbit-ring ring-two" />
            <span className="orbit-doc">
              <Icon name="fileDoc" size={38} />
            </span>
            <span className="orbit-chip chip-one">
              138****8000
            </span>
            <span className="orbit-chip chip-two">
              〈邮箱1〉
            </span>
          </div>
          <span className="eyebrow">从一份文件开始</span>
          <h2>
            把文件留在本机，
            <br />
            把敏感信息交还给判断。
          </h2>
          <p className="empty-lead">
            导入 PDF、DOCX、XLSX、TXT、MD、CSV，或让本机 Office 转换 DOC、RTF、XLS、PPT、PPTX。内置规则会先标出敏感信息，
            再由你逐项确认、补标和调整代号。
          </p>
          <div className="empty-actions">
            <button
              type="button"
              className="btn btn-primary btn-large"
              onClick={chooseFiles}
              disabled={importState.active}
              data-testid="empty-choose-files"
            >
              <Icon name="upload" size={18} /> 选择文件
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-large"
              onClick={chooseFolder}
              disabled={importState.active}
              data-testid="empty-choose-folder"
            >
              <Icon name="folder" size={18} /> 导入整个文件夹
            </button>
          </div>
          <p className="drop-hint">也可以将文件拖放到这里 · 单文件上限 100 MB</p>
          <div className="empty-steps">
            <div>
              <span>01</span>
              <strong>本机解析</strong>
              <small>文件只交给本机引擎</small>
            </div>
            <i />
            <div>
              <span>02</span>
              <strong>人工确认</strong>
              <small>命中项可取消、可补标</small>
            </div>
            <i />
            <div>
              <span>03</span>
              <strong>带走代号</strong>
              <small>导出副本与私密映射</small>
            </div>
          </div>
        </section>
        <section className="empty-format-strip">
          <div>
            <span className="format-tile pdf">PDF</span>
            <p>
              <strong>含文本数字 PDF</strong>
              <small>内容级擦除并覆盖代号</small>
            </p>
          </div>
          <div>
            <span className="format-tile docx">DOCX</span>
            <p>
              <strong>正文与页眉页脚</strong>
              <small>保留基础段落与文字样式</small>
            </p>
          </div>
          <div>
            <span className="format-tile xlsx">XLSX</span>
            <p>
              <strong>单元格与共享字符串</strong>
              <small>替换后复检公式与隐藏表</small>
            </p>
          </div>
        </section>
      </div>
    );
  }

  return (
    <div
      className={`review-workspace ${dragActive ? "is-dragging" : ""}`}
      onDragEnter={onDragEnter}
      onDragOver={(event) => event.preventDefault()}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
    >
      {importInputs}
      {dragActive && (
        <div className="drag-overlay" aria-hidden="true">
          <Icon name="upload" size={28} />
          <strong>松开即可导入</strong>
          <span>支持 PDF、DOCX、XLSX、TXT、MD、CSV；旧版 DOC、RTF、XLS、PPT、PPTX 由本机 Office 转入</span>
        </div>
      )}
      {importProgress}

      <section className="stats-row" aria-label="项目统计">
        <div className="stat-card">
          <span className="stat-icon files">
            <Icon name="layers" size={18} />
          </span>
          <div>
            <strong data-testid="stat-files">{project.stats.files}</strong>
            <span>已导入文件</span>
          </div>
          <small>现代格式 + 本机旧格式转换（PPT/PPTX 导出为 PDF）</small>
        </div>
        <div className="stat-card">
          <span className="stat-icon hits">
            <Icon name="scan" size={18} />
          </span>
          <div>
            <strong data-testid="stat-hits">{project.stats.hits}</strong>
            <span>识别命中项</span>
          </div>
          <small>{project.stats.manual} 项来自手动补标</small>
        </div>
        <div className="stat-card accent">
          <span className="stat-icon accepted">
            <Icon name="shield" size={18} />
          </span>
          <div>
            <strong data-testid="stat-accepted">{project.stats.accepted}</strong>
            <span>已采用脱敏</span>
          </div>
          <small>按所选模式处理命中项</small>
        </div>
        <div className="stat-card">
          <span className="stat-icon rejected">
            <Icon name="eyeOff" size={18} />
          </span>
          <div>
            <strong data-testid="stat-rejected">{project.stats.rejected}</strong>
            <span>已取消识别</span>
          </div>
          <small>这些内容会保留原文</small>
        </div>
        <div className="stat-card">
          <span className="stat-icon entities">
            <Icon name="key" size={18} />
          </span>
          <div>
            <strong>{project.entities.length}</strong>
            <span>项目代号实体</span>
          </div>
          <small>同实体跨文件共用代号</small>
        </div>
      </section>

      <section className="redaction-mode-bar card" aria-label="脱敏模式" data-testid="redaction-mode-bar">
        <div className="mode-bar-title">
          <span className="eyebrow">默认脱敏方式</span>
          <strong>同一实体保持统一；单条命中可单独覆盖</strong>
        </div>
        <div className="mode-options" role="group" aria-label="项目默认脱敏模式">
          {MODES.map((mode) => (
            <button
              key={mode.id}
              type="button"
              className={`mode-option ${defaultMode === mode.id ? "is-active" : ""}`}
              aria-pressed={defaultMode === mode.id}
              title={mode.hint}
              onClick={() => { if (defaultMode !== mode.id) void onProjectMode(mode.id); }}
              data-testid={`project-mode-${mode.id}`}
            >
              <strong>{mode.label}</strong><small>{mode.hint}</small>
            </button>
          ))}
        </div>
      </section>

      <div className="review-grid">
        <aside className="file-panel card">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">文件</span>
              <h3>本批材料</h3>
            </div>
            <div className="file-head-actions">
              <button
                type="button"
                className="icon-button"
                title="添加文件"
                aria-label="添加文件"
                onClick={chooseFiles}
                disabled={importState.active}
              >
                <Icon name="plus" size={17} />
              </button>
              <button
                type="button"
                className="icon-button"
                title="导入文件夹"
                aria-label="导入文件夹"
                onClick={chooseFolder}
                disabled={importState.active}
              >
                <Icon name="folder" size={17} />
              </button>
            </div>
          </div>
          <div className="file-list">
            {project.records.map((record) => (
              <button
                key={record.recordId}
                type="button"
                className={`file-row ${selectedRecordId === record.recordId ? "is-active" : ""}`}
                onClick={() => onSelectRecord(record.recordId)}
                data-testid={`record-item-${record.recordId}`}
              >
                <span className={`format-icon ${record.format}`}>
                  <Icon name={FORMAT_ICON[record.format]} size={20} />
                </span>
                <span className="file-row-body">
                  <strong title={record.relativePath}>{record.name}</strong>
                  <small>
                    {record.relativePath !== record.name ? record.relativePath : formatBytes(record.size)}
                  </small>
                  <span className="file-row-foot">
                    <span className={record.acceptedCount > 0 ? "has-hits" : ""}>
                      {record.acceptedCount} 项采用
                    </span>
                    <em>/ {record.hitCount} 项</em>
                    {record.warnings.length > 0 && (
                      <span className="file-warning" title={record.warnings.join("；")}>
                        <Icon name="alert" size={12} /> {record.warnings.length}
                      </span>
                    )}
                  </span>
                </span>
              </button>
            ))}
          </div>
          {!importState.active && importState.total > 0 && (
            <div className="import-log">
              <span>
                上次导入：新增 {importState.added}，重复 {importState.duplicates}
                {importState.errors.length > 0 ? `，失败 ${importState.errors.length}` : ""}
                {importState.cancelled ? "（已取消）" : ""}
              </span>
              {importState.errors.slice(0, 3).map((item) => (
                <p key={`${item.name}-${item.message}`} title={`${item.name}：${item.message}`}>
                  {item.name}：{item.message}
                </p>
              ))}
              {importState.errors.length > 3 && <p>另有 {importState.errors.length - 3} 项失败，请分批重试。</p>}
            </div>
          )}
          <div className="file-panel-foot">
            <Icon name="lock" size={13} />
            <span>原件只读保存在本机私有工作区</span>
          </div>
        </aside>

        <section className="preview-panel card">
          <header className="preview-head">
            <div className="preview-title">
              <span className="eyebrow">正文预览与补标</span>
              <h3 title={detail?.record.name ?? ""}>{detail?.record.name ?? "正在读取文件…"}</h3>
              {detail && (
                <div className="preview-badges">
                  <span className={`format-badge ${detail.record.format}`}>{formatLabel(detail.record.format)}</span>
                  <span>{formatBytes(detail.record.size)}</span>
                  <span>{detail.units.length} 个文本单元</span>
                  <span>{detail.hits.length} 处命中</span>
                </div>
              )}
            </div>
            <div className="preview-head-tools">
              <div className="preview-mode-tabs" role="tablist" aria-label="审阅视图">
                <button
                  type="button"
                  role="tab"
                  aria-selected={contentMode === "text"}
                  className={contentMode === "text" ? "is-active" : ""}
                  onClick={() => setContentMode("text")}
                  data-testid="preview-mode-text"
                >
                  <Icon name="edit" size={13} /> 文本校对
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={contentMode === "compare"}
                  className={contentMode === "compare" ? "is-active" : ""}
                  onClick={() => setContentMode("compare")}
                  data-testid="preview-mode-compare"
                  disabled={!detail}
                >
                  <Icon name="scan" size={13} /> 导出前后对照
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={contentMode === "layout"}
                  className={contentMode === "layout" ? "is-active" : ""}
                  onClick={() => setContentMode("layout")}
                  data-testid="preview-mode-layout"
                  disabled={!detail}
                >
                  <Icon name="image" size={13} /> 原版式预览
                </button>
              </div>
              {contentMode === "text" && (
                <div className="selection-tip">
                  <Icon name="edit" size={15} />
                  <span>在正文中拖选遗漏内容，即可手动补标</span>
                </div>
              )}
            </div>
          </header>

          {detail && detail.record.warnings.length > 0 && (
            <div className="warning-banner" role="note">
              <Icon name="alert" size={16} />
              <div>
                <strong>本文件的处理边界</strong>
                <ul>
                  {detail.record.warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          {contentMode === "compare" && detail ? (
            <div className="compare-preview" data-testid="redaction-compare">
              <div className="compare-summary-bar">
                <div className="compare-summary-text">
                  <strong>导出后文本预览</strong>
                  <span>按当前勾选、替换方式与代号实时计算 · 尚未写入副本</span>
                </div>
                {redactedPreview && (
                  <div className="compare-summary-chips">
                    <span className="is-replaced">已替换 {redactedPreview.summary.replaced}</span>
                    <span className={redactedPreview.summary.retained > 0 ? "is-retained" : ""}>保留原文 {redactedPreview.summary.retained}</span>
                    {redactedPreview.summary.removedWithCarrier > 0 && <span>随载体移除 {redactedPreview.summary.removedWithCarrier}</span>}
                  </div>
                )}
                {compareLoading && <span className="compare-loading"><Icon name="loader" size={13} className="spin" /> 正在生成对照…</span>}
              </div>
              {compareError ? (
                <div className="compare-state is-error" role="alert">
                  <Icon name="alert" size={24} />
                  <strong>暂时未能生成处理后预览</strong>
                  <p>{compareError}</p>
                  <button type="button" className="btn btn-secondary btn-small" onClick={() => setCompareReloadKey((value) => value + 1)}>重试</button>
                </div>
              ) : !redactedPreview ? (
                <div className="compare-grid is-loading" aria-label="正在加载导出前后对照">
                  {[0, 1].map((column) => (
                    <div className="compare-column" key={column}>
                      <div className="paper-skeleton"><span style={{ width: "36%" }} /><span style={{ width: "90%" }} /><span style={{ width: "72%" }} /><i /><span style={{ width: "84%" }} /></div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="compare-grid">
                  <section className="compare-column is-original">
                    <header className="compare-column-head">
                      <div><strong>审阅原文</strong><span>可在本栏拖选内容，手动补标遗漏项</span></div>
                      <span className="compare-badge">原文</span>
                    </header>
                    <div
                      className="compare-scroll compare-original-paper"
                      onMouseUp={captureSelection}
                      onKeyUp={captureSelection}
                      onTouchEnd={() => window.setTimeout(captureSelection, 40)}
                    >
                      {detail.units.map((unit) => (
                        <article className="paper-unit compare-unit" key={unit.id}>
                          <div className="unit-label">{unit.label}</div>
                          <div className="unit-body" data-unit-body data-unit-id={unit.id}>
                            {renderUnitContent(unit, hitsByUnit.get(unit.id) ?? [], activeHitId)}
                          </div>
                        </article>
                      ))}
                    </div>
                  </section>
                  <section className="compare-column is-redacted" data-testid="compare-redacted-pane">
                    <header className="compare-column-head">
                      <div><strong>导出后文本</strong><span>外部 AI 实际看到的文字与代号</span></div>
                      <span className="compare-badge is-redacted">处理后</span>
                    </header>
                    <div className="compare-scroll compare-redacted-paper">
                      {detail.units.map((unit, index) => {
                        const processed = redactedPreview.units[index];
                        const removed = processed?.omitted || processed?.removedOnExport;
                        return (
                          <article className="paper-unit compare-unit" key={unit.id}>
                            <div className="unit-label">{unit.label}</div>
                            {removed || !processed ? (
                              <div className="compare-omitted">
                                <Icon name="alert" size={14} />
                                <span>该载体在导出时整体移除，不输出文字或原图。</span>
                              </div>
                            ) : (
                              <div className="unit-body compare-plain-text">{processed.text || "（空内容）"}</div>
                            )}
                          </article>
                        );
                      })}
                    </div>
                  </section>
                </div>
              )}
              {redactedPreview && redactedPreview.summary.retained > 0 && (
                <p className="compare-retained-note" role="note">
                  <Icon name="alert" size={13} /> 有 {redactedPreview.summary.retained} 处命中已取消脱敏或保留原文；发给外部 AI 前请逐项确认。
                </p>
              )}
            </div>
          ) : contentMode === "layout" && detail ? (
            <LayoutPreview
              key={detail.record.recordId}
              projectId={project.id}
              recordId={detail.record.recordId}
              onBack={() => setContentMode("text")}
            />
          ) : (
            <div
              className={`document-paper ${detailLoading ? "is-loading" : ""}`}
              onMouseUp={captureSelection}
              onKeyUp={captureSelection}
              onTouchEnd={() => window.setTimeout(captureSelection, 40)}
              data-testid="document-paper"
            >
            {detailLoading || !detail ? (
              <div className="paper-skeleton" aria-label="正在加载预览">
                <span style={{ width: "32%" }} />
                <span style={{ width: "92%" }} />
                <span style={{ width: "86%" }} />
                <span style={{ width: "74%" }} />
                <i />
                <span style={{ width: "28%" }} />
                <span style={{ width: "88%" }} />
                <span style={{ width: "61%" }} />
              </div>
            ) : detail.units.length === 0 ? (
              <div className="paper-empty">
                <Icon name="file" size={30} />
                <strong>没有提取到可审阅的文字</strong>
                <p>扫描型 PDF 或纯图片内容不在本轮离线规则引擎的能力范围内，请查看文件警告。</p>
              </div>
            ) : (
              detail.units.map((unit) => (
                <article className="paper-unit" key={unit.id}>
                  <div className="unit-label">{unit.label}</div>
                  <div
                    className="unit-body"
                    data-unit-body
                    data-unit-id={unit.id}
                    data-testid={`unit-body-${unit.id}`}
                  >
                    {renderUnitContent(unit, hitsByUnit.get(unit.id) ?? [], activeHitId)}
                  </div>
                </article>
              ))
            )}
            </div>
          )}
        </section>

        <aside className="hit-panel card">
          <div className="hit-panel-head">
            <div>
              <span className="eyebrow">人工校对</span>
              <h3>
                命中清单 <span>{totalHits}</span>
              </h3>
            </div>
            <div className="hit-ratio" title="已采用 / 全部命中">
              <strong>{acceptedCount}</strong>
              <span>/ {totalHits} 已采用</span>
            </div>
          </div>

          <div className="hit-panel-meta">
            <p>勾选表示替换为代号；取消勾选则保留原文。</p>
            <div className="filter-pills" role="tablist" aria-label="命中来源筛选">
              <button
                type="button"
                role="tab"
                aria-selected={hitFilter === "all"}
                className={hitFilter === "all" ? "is-active" : ""}
                onClick={() => setHitFilter("all")}
              >
                全部 <span>{totalHits}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={hitFilter === "auto"}
                className={hitFilter === "auto" ? "is-active" : ""}
                onClick={() => setHitFilter("auto")}
              >
                自动 <span>{totalHits - manualCount}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={hitFilter === "manual"}
                className={hitFilter === "manual" ? "is-active" : ""}
                onClick={() => setHitFilter("manual")}
              >
                手动 <span>{manualCount}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={hitFilter === "accepted"}
                className={hitFilter === "accepted" ? "is-active" : ""}
                onClick={() => setHitFilter("accepted")}
              >
                已采用 <span>{acceptedCount}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={hitFilter === "rejected"}
                className={hitFilter === "rejected" ? "is-active" : ""}
                onClick={() => setHitFilter("rejected")}
              >
                保留原文 <span>{totalHits - acceptedCount}</span>
              </button>
            </div>
          </div>

          {(manualDraft || manualError) && (
            <div className={`manual-draft ${manualError && !manualDraft ? "has-error" : ""}`} data-testid="manual-draft">
              {manualDraft ? (
                <>
                  <div className="manual-draft-head">
                    <span className="manual-label">
                      <Icon name="edit" size={13} /> 手动补标
                    </span>
                    <button
                      type="button"
                      className="icon-plain"
                      aria-label="取消手动补标"
                      onClick={() => {
                        setManualDraft(null);
                        setManualError("");
                      }}
                    >
                      <Icon name="close" size={15} />
                    </button>
                  </div>
                  <div className="manual-snippet" title={manualDraft.value}>
                    “{manualDraft.value}”
                  </div>
                  <label className="manual-alias-label" htmlFor="manual-alias">
                    自定义代号 <small>留空则自动生成</small>
                  </label>
                  <input
                    id="manual-alias"
                    data-testid="manual-alias"
                    className="manual-alias-input"
                    value={manualDraft.alias}
                    maxLength={64}
                    placeholder="例如：〈项目编号1〉"
                    onChange={(event) => {
                      setManualDraft({ ...manualDraft, alias: event.target.value });
                      if (manualError) setManualError("");
                    }}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") {
                        event.preventDefault();
                        void confirmManual();
                      } else if (event.key === "Escape") {
                        setManualDraft(null);
                        setManualError("");
                      }
                    }}
                  />
                  {manualError && (
                    <p className="manual-error" role="alert">
                      {manualError}
                    </p>
                  )}
                  <div className="manual-actions">
                    <button
                      type="button"
                      className="btn btn-primary btn-small"
                      disabled={addingManual}
                      onClick={() => void confirmManual()}
                      data-testid="manual-confirm"
                    >
                      {addingManual ? <Icon name="loader" size={14} className="spin" /> : <Icon name="check" size={14} />}
                      {addingManual ? "正在添加" : "确认补标"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-quiet btn-small"
                      onClick={() => {
                        setManualDraft(null);
                        setManualError("");
                      }}
                    >
                      重新选择
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <Icon name="info" size={15} />
                  <span>{manualError}</span>
                </>
              )}
            </div>
          )}

          <div className="hit-list" data-testid="hit-list">
            {detailLoading || !detail ? (
              <div className="hit-skeleton">
                <span />
                <span />
                <span />
              </div>
            ) : filteredHits.length === 0 ? (
              <div className="hit-empty">
                <Icon name={hitFilter === "manual" ? "edit" : "scan"} size={26} />
                <strong>
                  {hitFilter === "manual"
                    ? "还没有手动补标"
                    : hitFilter === "accepted"
                      ? "还没有已采用的命中"
                      : hitFilter === "rejected"
                        ? "没有保留原文的命中"
                        : "暂未发现命中项"}
                </strong>
                <p>
                  {hitFilter === "manual"
                    ? "在正文里拖选需要脱敏的文字，即可在这里补充代号。"
                    : hitFilter === "accepted"
                      ? "勾选命中项后，它会出现在这里并参与导出。"
                      : hitFilter === "rejected"
                        ? "取消勾选的命中项会保留原文，并集中显示在这里供复核。"
                        : "可切换上方筛选分类，也可在正文中拖选内容手动补标。"}
                </p>
              </div>
            ) : (
              filteredHits.map((hit) => {
                const pending = pendingHitIds.has(hit.id);
                return (
                  <article
                    key={hit.id}
                    data-hit-card={hit.id}
                    data-testid={`hit-card-${hit.id}`}
                    className={[
                      "hit-card",
                      !hit.accepted ? "is-rejected" : "",
                      hit.manual ? "is-manual" : "",
                      activeHitId === hit.id ? "is-active" : "",
                    ].join(" ")}
                    onClick={() => focusHit(hit.id, "card")}
                  >
                    <div className="hit-card-top">
                      <label
                        className="checkbox-control"
                        title={hit.accepted ? "取消脱敏，保留原文" : "采用脱敏，替换为代号"}
                        onClick={(event) => event.stopPropagation()}
                      >
                        <input
                          type="checkbox"
                          checked={hit.accepted}
                          disabled={pending}
                          onChange={() => void toggleHitSafe(hit)}
                          aria-label={`${hit.accepted ? "取消" : "采用"}脱敏：${hit.displayLabel} ${hit.value}`}
                          data-testid={`hit-checkbox-${hit.id}`}
                        />
                        <span className="checkbox-ui">
                          {pending ? <Icon name="loader" size={12} className="spin" /> : <Icon name="check" size={12} />}
                        </span>
                      </label>
                      <span className={`hit-label ${hit.label}`}>{hit.displayLabel}</span>
                      <span className={`source-pill ${hit.manual ? "manual" : ""}`}>
                        {hit.manual ? <Icon name="edit" size={11} /> : null}
                        {sourceLabel(hit.source)}
                      </span>
                      <span className="hit-confidence" title="规则置信度">
                        {Math.round(hit.confidence * 100)}%
                      </span>
                    </div>
                    <div className={`hit-value ${hit.accepted ? "" : "is-muted"}`} title={hit.value}>
                      {hit.value}
                    </div>
                    {hit.accepted && (
                      <label className="hit-mode-row" onClick={(event) => event.stopPropagation()}>
                        <span>本条脱敏方式</span>
                        <select
                          value={hit.mode ?? ""}
                          onChange={(event) => void onHitMode(hit.id, (event.target.value || null) as RedactionMode | null)}
                          aria-label={`脱敏方式：${hit.displayLabel}`}
                          data-testid={`hit-mode-${hit.id}`}
                        >
                          <option value="">跟随默认（{MODES.find((m) => m.id === entityMode(hit))?.label}）</option>
                          {MODES.map((mode) => <option key={mode.id} value={mode.id}>{mode.label}</option>)}
                        </select>
                        {hit.mode && <button type="button" className="btn btn-quiet btn-small" onClick={() => void onHitMode(hit.id, null)}>恢复默认</button>}
                      </label>
                    )}
                    {hit.accepted && hit.entityId ? (
                      <>
                        <AliasEditor
                          key={`${hit.entityId}`}
                          entityId={hit.entityId}
                          alias={hit.alias}
                          onSave={onSaveAlias}
                        />
                        {!hit.manual && hit.entityId && entityById.get(hit.entityId)?.mode && (
                          <button
                            type="button"
                            className="btn btn-quiet btn-small entity-mode-clear"
                            onClick={(event) => { event.stopPropagation(); void onEntityMode(hit.entityId!, null); }}
                          >
                            重置该实体脱敏方式
                          </button>
                        )}
                      </>
                    ) : (
                      <div className="hit-rejected-note">
                        <Icon name="eyeOff" size={14} />
                        <span>{hit.accepted ? "该命中没有可用代号" : "已取消识别 · 导出时保留原文"}</span>
                        {!hit.accepted && (
                          <button
                            type="button"
                            onClick={(event) => {
                              event.stopPropagation();
                              void toggleHitSafe(hit);
                            }}
                            disabled={pending}
                          >
                            重新采用
                          </button>
                        )}
                      </div>
                    )}
                    <HitNoteEditor hitId={hit.id} note={hit.note ?? ""} onSave={onSaveHitNote} />
                    <div className="hit-card-foot">
                      <span>
                        {hit.manual ? "人工选取" : "自动识别"} · {hit.unitId}
                      </span>
                      <button
                        type="button"
                        className="locate-button"
                        onClick={(event) => {
                          event.stopPropagation();
                          focusHit(hit.id, "card");
                        }}
                      >
                        定位原文 <Icon name="arrowUpRight" size={12} />
                      </button>
                    </div>
                  </article>
                );
              })
            )}
          </div>
        </aside>
      </div>

      <div className="review-bottom-bar">
        <div>
          <Icon name="shield" size={16} />
          <span>
            当前 <strong>{project.stats.accepted}</strong> 处已采用脱敏，对应{" "}
            <strong>{project.entities.filter((entity) => entity.acceptedCount > 0).length}</strong>{" "}
            个代号实体
          </span>
        </div>
        <button type="button" className="btn btn-primary" onClick={onGoHandoff} data-testid="go-handoff">
          去导出与还原 <Icon name="arrowRight" size={16} />
        </button>
      </div>
    </div>
  );
}
