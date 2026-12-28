import { useEffect, useMemo, useState } from "react";
import type { CustomRule, HeaderMatchType, Project, RuleCategory, RuleTarget, RulesConfig } from "../types";
import { Icon } from "./Icons";

const EMPTY_RULES: RulesConfig = { extended: false, stat_ner: false, disabled_builtin: [], custom: [], whitelist: [] };
const EMPTY_RULE: CustomRule = { label: "", displayLabel: "", kind: "regex", pattern: "", priority: 70, confidence: 0.95, target: "all", header: null, category: "general", enabled: true };
const EMPTY_HEADER = { pattern: "", matchType: "plainText" as HeaderMatchType, searchRows: 1 };
const TARGET_LABELS: Record<RuleTarget, string> = { all: "全文", text: "正文文本", spreadsheet: "电子表格", docx_table: "Word 表格" };
const CATEGORY_OPTIONS: { value: RuleCategory; label: string }[] = [
  { value: "general", label: "通用自定义" },
  { value: "personal_info", label: "个人基本信息" },
  { value: "financial_info", label: "财务审计" },
  { value: "technical_info", label: "IT 审计" },
  { value: "project_info", label: "项目工程" },
  { value: "organization_info", label: "组织信息" },
];

export function AdvancedRulesPanel({
  project,
  onSave,
}: {
  project: Project;
  onSave: (rules: RulesConfig) => Promise<{ ok: boolean; error?: string; project?: Project }>;
}) {
  const [draft, setDraft] = useState<RulesConfig>(project.rules ?? EMPTY_RULES);
  const [newRule, setNewRule] = useState<CustomRule>(EMPTY_RULE);
  const [literal, setLiteral] = useState("");
  const [regex, setRegex] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  useEffect(() => { setDraft(project.rules ?? EMPTY_RULES); setError(""); setNotice(""); }, [project.id, project.revision]);
  const dirty = useMemo(() => JSON.stringify(draft) !== JSON.stringify(project.rules ?? EMPTY_RULES), [draft, project.rules]);

  const addRule = () => {
    const label = newRule.label.trim();
    const displayLabel = newRule.displayLabel.trim();
    const pattern = newRule.pattern.trim();
    const tableTarget = newRule.target === "spreadsheet" || newRule.target === "docx_table";
    if (newRule.header && !tableTarget) { setError("表头作用域需配合电子表格或 Word 表格目标"); return; }
    if (newRule.header && (!Number.isInteger(newRule.header.searchRows) || newRule.header.searchRows < 1 || newRule.header.searchRows > 100)) { setError("表头搜索行数需为 1–100 的整数"); return; }
    if (newRule.header && !newRule.header.pattern.trim() && newRule.header.matchType !== "plainText") { setError("空表头仅支持纯文本整列模式"); return; }
    if (!/^[a-z][a-z0-9_]{1,39}$/.test(label)) { setError("规则标识须为 2–40 位小写字母、数字或下划线，且以字母开头"); return; }
    if (!displayLabel || !pattern) { setError("请填写显示名称和匹配内容"); return; }
    if (draft.custom.some((item) => item.label === label)) { setError("规则标识已存在"); return; }
    if (draft.custom.length >= 100) { setError("自定义规则最多 100 条"); return; }
    const normalizedHeader = newRule.header ? { ...newRule.header, pattern: newRule.header.pattern.trim() } : null;
    setDraft((current) => ({ ...current, custom: [...current.custom, { ...newRule, label, displayLabel, pattern, header: normalizedHeader, category: newRule.category ?? "general", enabled: newRule.enabled !== false }] }));
    setNewRule(EMPTY_RULE); setError(""); setNotice("");
  };
  const addWhitelist = (kind: "literal" | "regex") => {
    const pattern = (kind === "literal" ? literal : regex).trim();
    if (!pattern) { setError("请输入白名单内容"); return; }
    if (draft.whitelist.some((item) => item.kind === kind && item.pattern === pattern)) { setError("该白名单已存在"); return; }
    if (draft.whitelist.length >= 200) { setError("白名单最多 200 条"); return; }
    setDraft((current) => ({ ...current, whitelist: [...current.whitelist, { kind, pattern }] }));
    if (kind === "literal") setLiteral(""); else setRegex("");
    setError(""); setNotice("");
  };
  const save = async () => {
    if (!dirty || saving) return;
    setSaving(true); setError(""); setNotice("");
    const result = await onSave(draft);
    setSaving(false);
    if (result.ok) setNotice("规则已保存，命中结果已按新的规则配置重建。");
    else setError(result.error || "规则保存失败");
  };
  return (
    <section className="card advanced-rules" data-testid="advanced-rules">
      <header className="step-head">
        <span className="step-index">专</span>
        <div><span className="eyebrow">本地规则扩展</span><h3>自定义正则、扩展规则与白名单</h3></div>
        <label className="advanced-switch"><input type="checkbox" checked={draft.extended} onChange={(e) => setDraft({ ...draft, extended: e.target.checked })} /> 启用扩展规则与标签弱识别</label>
        <label className="advanced-switch" title="随应用分发的本地线性模型，仅识别人名与机构名；不下载模型、不联网。"><input type="checkbox" checked={Boolean(draft.stat_ner)} onChange={(e) => setDraft({ ...draft, stat_ner: e.target.checked })} /> 启用本地统计 NER（人名 / 机构名）</label>
      </header>
      <p className="step-lead">
        扩展集另含 IPv4、车牌与多类证件线索；显式标签后的姓名、机构、地址由本地启发式识别。统计 NER 是随包交付的可选线性模型，仅在本地对合成语料学习到的人名与机构名打分，对未见名称、手写体、复杂别名与跨语言仅作补充，所有命中都必须人工复核。自定义正则采用 Python 语法，白名单优先屏蔽命中。
        单条文本命中数有安全上限，避免宽泛表达式拖慢审阅。
      </p>
      <div className="advanced-add-grid">
        <div className="advanced-add">
          <strong>新增自定义规则</strong>
          <div className="advanced-fields">
            <input aria-label="规则标识" placeholder="rule_id，例如 project_code" value={newRule.label} onChange={(e) => setNewRule({ ...newRule, label: e.target.value })} />
            <input aria-label="规则显示名" placeholder="显示名，例如 项目编号" value={newRule.displayLabel} onChange={(e) => setNewRule({ ...newRule, displayLabel: e.target.value })} />
            <select aria-label="规则类型" value={newRule.kind} onChange={(e) => setNewRule({ ...newRule, kind: e.target.value as "regex" | "keyword" })}>
              <option value="regex">正则表达式</option><option value="keyword">字面关键词</option>
            </select>
            <input aria-label="规则模式" placeholder={newRule.kind === "regex" ? "例如 ZX-[0-9]{6}" : "例如 青禾项目"} value={newRule.pattern} onChange={(e) => setNewRule({ ...newRule, pattern: e.target.value })} />
            <select aria-label="规则作用域" value={newRule.target} onChange={(e) => {
              const target = e.target.value as RuleTarget;
              setNewRule({ ...newRule, target, header: target === "spreadsheet" || target === "docx_table" ? newRule.header : null });
            }}>
              <option value="all">全文（所有载体）</option>
              <option value="text">仅正文文本（不含表格与电子表格）</option>
              <option value="spreadsheet">仅电子表格</option>
              <option value="docx_table">仅 Word 表格</option>
            </select>
            <select aria-label="规则分类" value={newRule.category ?? "general"} onChange={(e) => setNewRule({ ...newRule, category: e.target.value as RuleCategory })}>
              {CATEGORY_OPTIONS.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}
            </select>
            {(newRule.target === "spreadsheet" || newRule.target === "docx_table") && (
              <label className="advanced-scope-toggle">
                <input aria-label="启用表头作用域" type="checkbox" checked={newRule.header !== null} onChange={(e) => setNewRule({ ...newRule, header: e.target.checked ? { ...EMPTY_HEADER } : null })} />
                仅作用于表头命中的列
              </label>
            )}
            {newRule.header && (
              <>
                <input aria-label="表头匹配文本" placeholder="表头，例如 联系电话；留空表示整列数据行" value={newRule.header.pattern} onChange={(e) => setNewRule({ ...newRule, header: newRule.header ? { ...newRule.header, pattern: e.target.value } : null })} />
                <select aria-label="表头匹配方式" value={newRule.header.matchType} onChange={(e) => setNewRule({ ...newRule, header: newRule.header ? { ...newRule.header, matchType: e.target.value as HeaderMatchType } : null })}>
                  <option value="plainText">整格纯文本（忽略大小写）</option>
                  <option value="wildcard">通配符 *</option>
                  <option value="regex">整格正则</option>
                </select>
                <label>搜索表头行数 <input aria-label="表头搜索行数" type="number" min={1} max={100} value={newRule.header.searchRows} onChange={(e) => setNewRule({ ...newRule, header: newRule.header ? { ...newRule.header, searchRows: Number(e.target.value) || 1 } : null })} /></label>
              </>
            )}
            <label>优先级 <input type="number" min={1} max={150} value={newRule.priority} onChange={(e) => setNewRule({ ...newRule, priority: Number(e.target.value) || 60 })} /></label>
            <button type="button" className="btn btn-ghost btn-small" onClick={addRule} data-testid="custom-rule-add"><Icon name="plus" size={14} /> 加入规则</button>
          </div>
          {draft.custom.map((rule) => (
            <div className="advanced-chip" key={rule.label}>
              <label className="advanced-chip-check" title="启用或停用该自定义规则"><input type="checkbox" aria-label={`启用规则 ${rule.label}`} checked={rule.enabled !== false} onChange={(e) => setDraft({ ...draft, custom: draft.custom.map((item) => item.label === rule.label ? { ...item, enabled: e.target.checked } : item) })} /></label>
              <code>{rule.label}</code><span>{rule.displayLabel} · {rule.kind === "regex" ? "正则" : "关键词"} · <b>{rule.pattern}</b> · {TARGET_LABELS[rule.target ?? "all"] ?? "全文"}{rule.header ? ` · 表头「${rule.header.pattern || "整列"}」/前${rule.header.searchRows}行` : ""}</span>
              <select aria-label={`规则分类 ${rule.label}`} value={rule.category ?? "general"} onChange={(e) => setDraft({ ...draft, custom: draft.custom.map((item) => item.label === rule.label ? { ...item, category: e.target.value as RuleCategory } : item) })}>
                {CATEGORY_OPTIONS.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}
              </select>
              <button type="button" aria-label={`移除规则 ${rule.label}`} onClick={() => setDraft({ ...draft, custom: draft.custom.filter((item) => item.label !== rule.label) })}><Icon name="close" size={12} /></button>
            </div>
          ))}
        </div>
        <div className="advanced-add">
          <strong>新增白名单（不脱敏）</strong>
          <div className="advanced-fields">
            <input aria-label="字面白名单" placeholder="字面内容，例如 400-000-0000" value={literal} onChange={(e) => setLiteral(e.target.value)} />
            <button type="button" className="btn btn-ghost btn-small" onClick={() => addWhitelist("literal")}>加入字面白名单</button>
            <input aria-label="正则白名单" placeholder="正则，例如 ^ORDER-[0-9]+$" value={regex} onChange={(e) => setRegex(e.target.value)} />
            <button type="button" className="btn btn-ghost btn-small" onClick={() => addWhitelist("regex")}>加入正则白名单</button>
          </div>
          {draft.whitelist.map((item, index) => (
            <div className="advanced-chip" key={`${item.kind}-${item.pattern}`}>
              <code>{item.kind === "regex" ? "regex" : "literal"}</code><span><b>{item.pattern}</b></span>
              <button type="button" aria-label={`移除白名单 ${item.pattern}`} onClick={() => setDraft({ ...draft, whitelist: draft.whitelist.filter((_, i) => i !== index) })}><Icon name="close" size={12} /></button>
            </div>
          ))}
        </div>
      </div>
      {error && <p className="keyword-error" role="alert"><Icon name="alert" size={14} /> {error}</p>}
      {notice && <p className="keyword-notice" role="status"><Icon name="checkCircle" size={15} /> {notice}</p>}
      <div className="keyword-save-row">
        <span className="keyword-save-state">{dirty ? <><i className="dirty-dot" /> 有未保存的规则修改</> : <><Icon name="check" size={13} /> 与已保存规则一致</>}</span>
        <div className="keyword-save-actions">
          {dirty && <button type="button" className="btn btn-quiet btn-small" onClick={() => { setDraft(project.rules ?? EMPTY_RULES); setError(""); }}>放弃修改</button>}
          <button type="button" className="btn btn-primary" disabled={!dirty || saving} onClick={() => void save()} data-testid="rules-config-save">{saving ? <Icon name="loader" size={15} className="spin" /> : <Icon name="check" size={15} />} {saving ? "正在重新识别…" : "保存规则并重新识别"}</button>
        </div>
      </div>
    </section>
  );
}
