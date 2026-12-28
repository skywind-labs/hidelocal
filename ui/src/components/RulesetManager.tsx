import { useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  exportRuleset,
  getRulesHistory,
  importRuleset,
  previewRulesetImport,
  rollbackRules,
  updateRules,
} from "../api";
import type {
  Project,
  RuleCategory,
  RuleHistory,
  RuleHistoryEntry,
  RulesConfig,
  RulesetImportPreview,
  RulesetPayload,
} from "../types";
import { Icon } from "./Icons";

const CATEGORY_ORDER: RuleCategory[] = [
  "personal_info",
  "financial_info",
  "technical_info",
  "project_info",
  "organization_info",
  "vehicle_info",
  "general",
];
const CATEGORY_LABELS: Record<RuleCategory, string> = {
  general: "通用自定义",
  personal_info: "个人基本信息",
  financial_info: "财务与金融",
  technical_info: "IT 与技术",
  project_info: "项目与工程",
  organization_info: "组织信息",
  vehicle_info: "车辆信息",
};

function messageOf(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function shortChecksum(value?: string | null): string {
  if (!value) return "—";
  const digest = value.replace(/^sha256:/, "");
  return `sha256:${digest.slice(0, 12)}…`;
}

function formatTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN", { hour12: false });
}

function triggerDownload(payload: RulesetPayload) {
  const blob = new Blob([`${JSON.stringify(payload, null, 2)}\n`], { type: "application/json;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `${payload.ruleset_id}-${payload.version}.ruleset.json`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function RulesetManager({
  project,
  onProjectChanged,
}: {
  project: Project;
  onProjectChanged: (project: Project) => void | Promise<void>;
}) {
  const baseRules = project.rules;
  const meta = project.rulesMeta;
  const catalog = project.ruleCatalog ?? [];
  const [builtinDraft, setBuiltinDraft] = useState<{ disabled: string[]; extended: boolean }>({
    disabled: baseRules?.disabled_builtin ?? [],
    extended: Boolean(baseRules?.extended),
  });
  const [savingBuiltin, setSavingBuiltin] = useState(false);

  const [rulesetId, setRulesetId] = useState(project.id);
  const [exportVersion, setExportVersion] = useState("1.0.0");
  const [exportName, setExportName] = useState(project.name);
  const [exportDescription, setExportDescription] = useState("");
  const [exporting, setExporting] = useState(false);

  const fileRef = useRef<HTMLInputElement>(null);
  const [raw, setRaw] = useState<unknown>(null);
  const [fileName, setFileName] = useState("");
  const [mode, setMode] = useState<"merge" | "replace">("merge");
  const [preview, setPreview] = useState<RulesetImportPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [importing, setImporting] = useState(false);
  const [fileError, setFileError] = useState("");

  const [history, setHistory] = useState<RuleHistory | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [rollingBack, setRollingBack] = useState<number | null>(null);
  const [notice, setNotice] = useState("");
  const [actionError, setActionError] = useState("");
  const [historyTick, setHistoryTick] = useState(0);

  useEffect(() => {
    setBuiltinDraft({
      disabled: baseRules?.disabled_builtin ?? [],
      extended: Boolean(baseRules?.extended),
    });
  }, [project.id, project.revision, baseRules]);

  useEffect(() => {
    setRulesetId(project.id);
    setExportName(project.name);
    setExportVersion("1.0.0");
    setExportDescription("");
    setRaw(null);
    setFileName("");
    setPreview(null);
    setFileError("");
    setMode("merge");
  }, [project.id]);

  const historyVersion = meta?.version ?? 0;
  useEffect(() => {
    let alive = true;
    setHistoryLoading(true);
    setHistoryError("");
    void getRulesHistory(project.id)
      .then((result) => {
        if (alive) setHistory(result);
      })
      .catch((error: unknown) => {
        if (alive) setHistoryError(messageOf(error, "规则版本历史读取失败"));
      })
      .finally(() => {
        if (alive) setHistoryLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [project.id, historyVersion, historyTick]);

  const currentRules: RulesConfig = useMemo(
    () => ({
      extended: builtinDraft.extended,
      stat_ner: Boolean(baseRules?.stat_ner),
      disabled_builtin: builtinDraft.disabled,
      custom: baseRules?.custom ?? [],
      whitelist: baseRules?.whitelist ?? [],
    }),
    [baseRules, builtinDraft],
  );
  const builtinDirty = useMemo(() => {
    const normalized = (rules?: RulesConfig) => JSON.stringify({
      extended: Boolean(rules?.extended),
      disabled: [...(rules?.disabled_builtin ?? [])].sort(),
    });
    return normalized(currentRules) !== normalized(baseRules);
  }, [baseRules, currentRules]);

  const categories = CATEGORY_ORDER.filter((category) => catalog.some((item) => item.category === category));
  const enabledCatalogCount = catalog.filter((item) => {
    if (builtinDraft.disabled.includes(item.id)) return false;
    return item.group === "base" || builtinDraft.extended;
  }).length;

  const toggleBuiltin = (id: string, group: "base" | "extended", checked: boolean) => {
    setNotice("");
    setActionError("");
    setBuiltinDraft((current) => {
      const disabled = checked
        ? current.disabled.filter((item) => item !== id)
        : Array.from(new Set([...current.disabled, id]));
      return { disabled, extended: checked && group === "extended" ? true : current.extended };
    });
  };

  const saveBuiltin = async () => {
    if (!builtinDirty || savingBuiltin) return;
    setSavingBuiltin(true);
    setActionError("");
    setNotice("");
    try {
      const updated = await updateRules(project.id, currentRules);
      await onProjectChanged(updated);
      setNotice(`内置规则启停已保存为规则版本 v${updated.rulesMeta?.version ?? "?"}，自动命中已重建。`);
    } catch (error) {
      setActionError(messageOf(error, "内置规则启停保存失败"));
    } finally {
      setSavingBuiltin(false);
    }
  };

  const doExport = async () => {
    if (exporting) return;
    setExporting(true);
    setActionError("");
    setNotice("");
    try {
      const payload = await exportRuleset(project.id, {
        rulesetId: rulesetId.trim(),
        version: exportVersion.trim(),
        displayName: exportName.trim(),
        description: exportDescription.trim(),
      });
      triggerDownload(payload);
      setNotice(`已导出 ${payload.ruleset_id}@${payload.version}，共 ${payload.rules.length} 条自定义规则，校验和 ${shortChecksum(payload.checksum)}。`);
    } catch (error) {
      setActionError(messageOf(error, "规则包导出失败"));
    } finally {
      setExporting(false);
    }
  };

  const runPreview = async (candidateRaw: unknown, candidateMode: "merge" | "replace") => {
    setPreviewing(true);
    setFileError("");
    setPreview(null);
    try {
      const result = await previewRulesetImport(project.id, candidateRaw, candidateMode);
      setPreview(result);
    } catch (error) {
      setFileError(messageOf(error, "规则包预览失败"));
    } finally {
      setPreviewing(false);
    }
  };

  const chooseFile = async (file: File | undefined) => {
    if (!file) return;
    // 允许用户修正文件后再次选择同一个文件名。
    if (fileRef.current) fileRef.current.value = "";
    setNotice("");
    setActionError("");
    setFileError("");
    setPreview(null);
    setRaw(null);
    if (file.size > 2_000_000) {
      setFileName(file.name);
      setFileError("规则包文件超过 2 MB，请确认选择的是规则包 JSON，而不是包含原件的项目备份。");
      return;
    }
    let parsed: unknown;
    try {
      parsed = JSON.parse(await file.text());
    } catch {
      setFileName(file.name);
      setFileError("所选文件不是有效的 JSON，未发送到本机服务。");
      return;
    }
    setFileName(file.name);
    setRaw(parsed);
    await runPreview(parsed, mode);
  };

  const changeMode = (next: "merge" | "replace") => {
    setMode(next);
    setNotice("");
    if (raw !== null) void runPreview(raw, next);
  };

  const confirmImport = async () => {
    if (raw === null || !preview || !preview.canApply || importing) return;
    setImporting(true);
    setFileError("");
    setActionError("");
    setNotice("");
    try {
      const result = await importRuleset(
        project.id, raw, mode, preview.incoming.checksum, preview.incoming.version,
      );
      await onProjectChanged(result.project);
      setHistory(result.history);
      setRaw(null);
      setFileName("");
      setPreview(null);
      if (fileRef.current) fileRef.current.value = "";
      setNotice(`已应用 ${result.rulesMeta.ruleset?.id ?? "规则包"}@${result.rulesMeta.ruleset?.version ?? ""}，当前规则版本 v${result.rulesMeta.version}。自动命中已重建，人工补标与代号映射保持不变。`);
    } catch (error) {
      setFileError(messageOf(error, "规则包导入失败"));
    } finally {
      setImporting(false);
    }
  };

  const rollback = async (entry: RuleHistoryEntry) => {
    if (entry.current || rollingBack !== null) return;
    setRollingBack(entry.version);
    setActionError("");
    setNotice("");
    try {
      const result = await rollbackRules(project.id, entry.version);
      await onProjectChanged(result.project);
      setHistory(result.history);
      setNotice(`已恢复规则版本 v${entry.version} 的配置，并生成新的可回滚版本 v${result.rulesMeta.version}。`);
    } catch (error) {
      setActionError(messageOf(error, "规则版本回滚失败"));
    } finally {
      setRollingBack(null);
    }
  };

  const applied = meta?.ruleset;
  return (
    <section className="card ruleset-manager" data-testid="ruleset-manager">
      <header className="ruleset-head">
        <div>
          <span className="eyebrow">规则包与版本</span>
          <h3>可携带、可验证、可回滚</h3>
          <p>规则包仅包含当前项目的自定义规则与白名单，不包含原件、命中原值或代号映射。它不会自动携带内置规则文本，基础引擎随应用更新。</p>
        </div>
        <div className="ruleset-version-badge" data-testid="ruleset-current-version">
          <span>当前规则版本</span>
          <strong>v{meta?.version ?? 0}</strong>
          <code title={meta?.checksum}>{shortChecksum(meta?.checksum)}</code>
        </div>
      </header>

      <div className="ruleset-status-grid">
        <div className="ruleset-status-card">
          <span className="ruleset-status-title"><Icon name="layers" size={15} /> 规则包来源</span>
          {applied ? (
            <>
              <strong>{applied.id}@{applied.version}</strong>
              <p>{applied.displayName} · {applied.mode === "replace" ? "替换导入" : "合并导入"} · {applied.ruleCount} 条自定义规则</p>
              <div className="ruleset-badges">
                <span className={`ruleset-badge ${applied.checksumVerified ? "ok" : "warn"}`}>{applied.checksumVerified ? "文件校验和通过" : "文件未带校验和"}</span>
                {applied.modified && <span className="ruleset-badge warn">导入后有手工修改</span>}
              </div>
            </>
          ) : (
            <>
              <strong>当前为项目自有配置</strong>
              <p>尚未应用外部规则包。导出的 JSON 可由其他项目通过合并或替换模式导入。</p>
            </>
          )}
        </div>
        <div className="ruleset-status-card">
          <span className="ruleset-status-title"><Icon name="book" size={15} /> 当前生效概况</span>
          <div className="ruleset-count-row">
            <span><b>{enabledCatalogCount}</b> / {catalog.length || meta?.counts.builtinTotal || 0} 内置规则启用</span>
            <span><b>{meta?.counts.customEnabled ?? 0}</b> / {meta?.counts.customTotal ?? 0} 自定义规则启用</span>
            <span><b>{meta?.counts.whitelist ?? 0}</b> 条白名单</span>
          </div>
          {meta?.conflicts && meta.conflicts.length > 0 ? (
            <ul className="ruleset-warnings">
              {meta.conflicts.map((item, index) => (
                <li key={`${item.code}-${index}`}><Icon name="alert" size={13} /> {item.message}</li>
              ))}
            </ul>
          ) : <p className="ruleset-ok-line"><Icon name="checkCircle" size={14} /> 未发现重复规则定义或显示名冲突。</p>}
        </div>
      </div>

      {(notice || actionError) && (
        <p className={actionError ? "keyword-error" : "keyword-notice"} role={actionError ? "alert" : "status"} data-testid="ruleset-notice">
          <Icon name={actionError ? "alert" : "checkCircle"} size={15} /> {actionError || notice}
        </p>
      )}

      <div className="ruleset-section">
        <div className="ruleset-section-head">
          <div>
            <span className="eyebrow">内置规则目录</span>
            <h4>按分类查看与启停</h4>
          </div>
          <div className="ruleset-inline-actions">
            <span className="ruleset-hint">扩展规则随总开关启用；在此取消后仍保持关闭，直到再次勾选。</span>
            {builtinDirty && <span className="ruleset-dirty"><i className="dirty-dot" /> 有未保存的启停修改</span>}
            <button type="button" className="btn btn-quiet btn-small" disabled={!builtinDirty || savingBuiltin} onClick={() => setBuiltinDraft({ disabled: baseRules?.disabled_builtin ?? [], extended: Boolean(baseRules?.extended) })}>放弃</button>
            <button type="button" className="btn btn-ghost btn-small" disabled={!builtinDirty || savingBuiltin} onClick={() => void saveBuiltin()} data-testid="builtin-rules-save">
              {savingBuiltin ? <Icon name="loader" size={14} className="spin" /> : <Icon name="check" size={14} />} {savingBuiltin ? "正在重建…" : "保存启停并重新识别"}
            </button>
          </div>
        </div>
        <div className="ruleset-catalog-groups">
          {categories.map((category) => (
            <div className="ruleset-catalog-group" key={category}>
              <div className="ruleset-category-title"><span>{CATEGORY_LABELS[category]}</span><em>{catalog.filter((item) => item.category === category && !builtinDraft.disabled.includes(item.id) && (item.group === "base" || builtinDraft.extended)).length} / {catalog.filter((item) => item.category === category).length}</em></div>
              <div className="ruleset-catalog-list">
                {catalog.filter((item) => item.category === category).map((item) => {
                  const checked = !builtinDraft.disabled.includes(item.id) && (item.group === "base" || builtinDraft.extended);
                  return (
                    <label className={`ruleset-catalog-row ${checked ? "" : "is-off"}`} key={item.id}>
                      <input type="checkbox" checked={checked} onChange={(event) => toggleBuiltin(item.id, item.group, event.target.checked)} data-testid={`builtin-toggle-${item.id}`} />
                      <span className="ruleset-catalog-main">
                        <span className="ruleset-catalog-line"><strong>{item.displayLabel}</strong><code>{item.id}</code>{item.group === "extended" && <em>扩展</em>}</span>
                        <span className="ruleset-catalog-desc">{item.description}</span>
                        <span className="ruleset-catalog-sample">样例 <code>{item.sample}</code></span>
                      </span>
                    </label>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="ruleset-two-col">
        <div className="ruleset-section ruleset-box">
          <div className="ruleset-section-head">
            <div>
              <span className="eyebrow">离线导出</span>
              <h4>导出当前规则包</h4>
            </div>
            <span className="ruleset-hint">导出会记录本地审计事件，不改变项目规则版本。</span>
          </div>
          <div className="ruleset-form-grid">
            <label>规则包 ID<input value={rulesetId} onChange={(event) => setRulesetId(event.target.value)} maxLength={64} placeholder="例如 it_audit_basic" data-testid="ruleset-export-id" /></label>
            <label>版本号<input value={exportVersion} onChange={(event) => setExportVersion(event.target.value)} maxLength={40} placeholder="1.0.0" data-testid="ruleset-export-version" /></label>
            <label>显示名称<input value={exportName} onChange={(event) => setExportName(event.target.value)} maxLength={80} data-testid="ruleset-export-name" /></label>
            <label className="span-2">说明（可选）<input value={exportDescription} onChange={(event) => setExportDescription(event.target.value)} maxLength={500} placeholder="适用场景、更新内容与兼容性提示" /></label>
          </div>
          <div className="ruleset-form-foot">
            <span><Icon name="info" size={14} /> 包内含规范化 JSON 的 SHA-256 校验和，用于发现损坏或误改，不等同于发布者身份签名。</span>
            <button type="button" className="btn btn-primary btn-small" disabled={exporting} onClick={() => void doExport()} data-testid="ruleset-export">
              {exporting ? <Icon name="loader" size={14} className="spin" /> : <Icon name="download" size={14} />} {exporting ? "正在生成…" : "下载规则包 JSON"}
            </button>
          </div>
        </div>

        <div className="ruleset-section ruleset-box">
          <div className="ruleset-section-head">
            <div>
              <span className="eyebrow">离线导入</span>
              <h4>先预览，再应用</h4>
            </div>
            <div className="ruleset-mode-switch">
              <label><input type="radio" name="ruleset-import-mode" checked={mode === "merge"} onChange={() => changeMode("merge")} data-testid="ruleset-mode-merge" /> 合并</label>
              <label><input type="radio" name="ruleset-import-mode" checked={mode === "replace"} onChange={() => changeMode("replace")} data-testid="ruleset-mode-replace" /> 替换</label>
            </div>
          </div>
          <p className="ruleset-import-help">{mode === "merge" ? "合并：保留现有规则、白名单和启停；同标识且定义不同会列出冲突并阻止导入。" : "替换：用规则包中的自定义规则与白名单整体替换当前内容；内置规则启停与扩展总开关保持当前设置。"}</p>
          <div className="ruleset-file-row">
            <input ref={fileRef} type="file" accept=".json,application/json" className="ruleset-file-input" onChange={(event) => void chooseFile(event.target.files?.[0])} data-testid="ruleset-file-input" aria-label="选择规则包 JSON 文件" />
            <button type="button" className="btn btn-ghost btn-small" onClick={() => fileRef.current?.click()} data-testid="ruleset-choose-file"><Icon name="upload" size={14} /> 选择规则包 JSON</button>
            <span className="ruleset-file-name">{fileName || "未选择文件；只读取本地 JSON，不会上传到网络"}</span>
            {raw !== null && <button type="button" className="btn btn-quiet btn-small" disabled={previewing || importing} onClick={() => void runPreview(raw, mode)}>重新预览</button>}
          </div>
          {previewing && <p className="ruleset-pending"><Icon name="loader" size={14} className="spin" /> 正在校验并模拟本项目的命中变化…</p>}
          {fileError && <p className="keyword-error" role="alert"><Icon name="alert" size={14} /> {fileError}</p>}
          {preview && (
            <div className="ruleset-preview" data-testid="ruleset-import-preview">
              <div className="ruleset-preview-title">
                <strong>{preview.incoming.displayName}</strong>
                <code>{preview.incoming.rulesetId}@{preview.incoming.version}</code>
                <span className={`ruleset-badge ${preview.incoming.checksumVerified ? "ok" : "warn"}`}>{preview.incoming.checksumVerified ? "校验和匹配" : "未携带校验和，已重新计算"}</span>
              </div>
              {preview.incoming.description && <p className="ruleset-preview-desc">{preview.incoming.description}</p>}
              <p className="ruleset-preview-meta">规则 {preview.incoming.ruleCount} 条（启用 {preview.incoming.enabledRuleCount}）· 白名单 {preview.incoming.whitelistCount} 条 · 校验和 <code title={preview.incoming.checksum}>{shortChecksum(preview.incoming.checksum)}</code></p>
              <div className="ruleset-change-list">
                <span className="add">新增 {preview.changes.added.length}</span>
                <span className="update">更新 {preview.changes.updated.length}</span>
                <span>不变 {preview.changes.unchanged.length}</span>
                <span className="remove">移除 {preview.changes.removed.length}</span>
              </div>
              {(preview.changes.added.length > 0 || preview.changes.updated.length > 0 || preview.changes.removed.length > 0) && (
                <p className="ruleset-change-names">
                  {preview.changes.added.length > 0 && <>新增：{preview.changes.added.join("、")}。<br /></>}
                  {preview.changes.updated.length > 0 && <>更新：{preview.changes.updated.join("、")}。<br /></>}
                  {preview.changes.removed.length > 0 && <>移除：{preview.changes.removed.join("、")}。</>}
                </p>
              )}
              {preview.conflicts.length > 0 && (
                <div className="ruleset-conflicts" role="alert">
                  <strong><Icon name="alert" size={14} /> 发现 {preview.conflicts.length} 个标识冲突，当前不能以合并模式应用</strong>
                  <ul>{preview.conflicts.map((item, index) => <li key={`${item.code}-${index}`}>{item.message}</li>)}</ul>
                </div>
              )}
              {preview.preview && (
                <div className="ruleset-impact">
                  <div className="ruleset-impact-totals">
                    <span>自动命中：<b>{preview.preview.beforeTotal}</b> → <b>{preview.preview.afterTotal}</b></span>
                    <span className={preview.preview.delta > 0 ? "up" : preview.preview.delta < 0 ? "down" : ""}>变化 {preview.preview.delta >= 0 ? "+" : ""}{preview.preview.delta}</span>
                  </div>
                  {preview.preview.records.some((item) => item.delta !== 0) && (
                    <div className="ruleset-impact-records">
                      {preview.preview.records.filter((item) => item.delta !== 0).map((item) => (
                        <span key={item.recordId}>{item.name} <b>{item.before} → {item.after}</b>（{item.delta > 0 ? "+" : ""}{item.delta}）</span>
                      ))}
                    </div>
                  )}
                  <p className="ruleset-impact-note">{preview.preview.note}</p>
                </div>
              )}
              <div className="ruleset-preview-actions">
                <button type="button" className="btn btn-quiet btn-small" disabled={importing} onClick={() => { setRaw(null); setFileName(""); setPreview(null); setFileError(""); if (fileRef.current) fileRef.current.value = ""; }}>取消</button>
                <button type="button" className="btn btn-primary btn-small" disabled={!preview.canApply || importing} onClick={() => void confirmImport()} data-testid="ruleset-import-confirm">
                  {importing ? <Icon name="loader" size={14} className="spin" /> : <Icon name="shield" size={14} />} {importing ? "正在应用并重建命中…" : preview.canApply ? `确认${mode === "merge" ? "合并" : "替换"}导入` : "存在冲突，先调整标识或模式"}
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="ruleset-section ruleset-box">
        <div className="ruleset-section-head">
          <div>
            <span className="eyebrow">版本历史</span>
            <h4>本机保留最近 50 次规则变更</h4>
          </div>
          <div className="ruleset-inline-actions">
            <span className="ruleset-hint">回滚会恢复当时规则与包元数据，并生成新的递增版本；不会删除现有版本。</span>
            <button type="button" className="btn btn-quiet btn-small" disabled={historyLoading} onClick={() => setHistoryTick((value) => value + 1)}><Icon name="refresh" size={13} /> 刷新</button>
          </div>
        </div>
        {historyError && <p className="keyword-error" role="alert"><Icon name="alert" size={14} /> {historyError}</p>}
        {historyLoading && !history && <p className="ruleset-pending"><Icon name="loader" size={14} className="spin" /> 正在读取版本历史…</p>}
        {history && history.items.length === 0 && <p className="ruleset-empty">暂无历史版本。首次保存规则、导入或回滚后，这里会出现可恢复的规则快照。</p>}
        {history && history.items.length > 0 && (
          <div className="ruleset-history-list" data-testid="ruleset-history">
            {history.items.map((entry) => (
              <div className={`ruleset-history-row ${entry.current ? "is-current" : ""}`} key={entry.version}>
                <div className="ruleset-history-version"><strong>v{entry.version}</strong>{entry.current && <span>当前</span>}</div>
                <div className="ruleset-history-main">
                  <div className="ruleset-history-reason">{entry.reason}</div>
                  <div className="ruleset-history-meta">{formatTime(entry.createdAt)} · 自定义 {entry.enabledCustomCount}/{entry.customCount} 启用 · 停用内置 {entry.disabledBuiltinCount} 条 · 白名单 {entry.whitelistCount} 条{entry.ruleset?.id ? ` · 规则包 ${entry.ruleset.id}@${entry.ruleset.version ?? ""}` : ""}</div>
                  <code title={entry.checksum}>{shortChecksum(entry.checksum)}</code>
                </div>
                <button type="button" className="btn btn-quiet btn-small" disabled={entry.current || rollingBack !== null} onClick={() => void rollback(entry)} data-testid={`ruleset-rollback-${entry.version}`}>
                  {rollingBack === entry.version ? <Icon name="loader" size={13} className="spin" /> : <Icon name="restore" size={13} />} {entry.current ? "使用中" : rollingBack === entry.version ? "正在回滚…" : "回滚到此版本"}
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
