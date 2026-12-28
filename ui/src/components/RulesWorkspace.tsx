import { useEffect, useMemo, useRef, useState } from "react";
import type { Project, RulesConfig } from "../types";
import { Icon } from "./Icons";
import { AdvancedRulesPanel } from "./AdvancedRulesPanel";
import { RulesetManager } from "./RulesetManager";

interface SaveKeywordsResult {
  ok: boolean;
  error?: string;
  keywords?: string[];
}

interface RulesWorkspaceProps {
  project: Project;
  onSave: (keywords: string[]) => Promise<SaveKeywordsResult>;
  onSaveRules: (rules: RulesConfig) => Promise<{ ok: boolean; error?: string; project?: Project }>;
  onRulesetChanged: (project: Project) => void | Promise<void>;
}

export function RulesWorkspace({ project, onSave, onSaveRules, onRulesetChanged }: RulesWorkspaceProps) {
  const catalog = project.ruleCatalog ?? [];
  const enabledCatalogCount = catalog.filter((item) => item.enabled).length;
  const [draft, setDraft] = useState<string[]>(project.keywords);
  const [input, setInput] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setDraft(project.keywords);
    setInput("");
    setError("");
    setNotice("");
    setSaving(false);
  }, [project.id]);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 3600);
    return () => window.clearTimeout(timer);
  }, [notice]);

  const dirty = useMemo(() => JSON.stringify(draft) !== JSON.stringify(project.keywords), [draft, project.keywords]);
  const keywordEntities = project.entities.filter((entity) => entity.label === "custom_keyword");
  const keywordHits = keywordEntities.reduce((sum, entity) => sum + entity.hitCount, 0);

  const addFromInput = () => {
    const parts = input
      .split(/[,，\r\n]+/)
      .map((part) => part.trim())
      .filter(Boolean);
    if (parts.length === 0) {
      setError("请输入要加入词典的关键词");
      return;
    }
    if (parts.some((part) => Array.from(part).length > 120)) {
      setError("单个关键词最多 120 个字符，请拆分或缩短后重试");
      return;
    }
    const next = [...draft];
    const existing = new Set(next.map((item) => item.toLocaleLowerCase()));
    let duplicate = false;
    let overflow = false;
    for (const term of parts) {
      const key = term.toLocaleLowerCase();
      if (existing.has(key)) {
        duplicate = true;
        continue;
      }
      if (next.length >= 200) {
        overflow = true;
        break;
      }
      next.push(term);
      existing.add(key);
    }
    if (next.length === draft.length) {
      setError(duplicate ? "这些关键词已经在当前词典中" : "未能添加关键词");
      return;
    }
    setDraft(next);
    setInput("");
    setError(overflow ? "已达到 200 个关键词上限，其余词条未添加" : duplicate ? "重复的关键词已自动忽略" : "");
    setNotice("");
    inputRef.current?.focus();
  };

  const removeKeyword = (index: number) => {
    setDraft((current) => current.filter((_, itemIndex) => itemIndex !== index));
    setError("");
    setNotice("");
  };

  const save = async () => {
    if (saving) return;
    if (input.trim()) {
      setError("输入框里还有未添加的关键词，请先按回车或点击「+」添加。");
      inputRef.current?.focus();
      return;
    }
    if (!dirty) return;
    setSaving(true);
    setError("");
    setNotice("");
    const result = await onSave(draft);
    setSaving(false);
    if (result.ok) {
      if (result.keywords) setDraft(result.keywords);
      setNotice("词典已保存，自动识别结果已按新规则重建。");
    } else {
      setError(result.error || "词典保存失败，请稍后重试");
    }
  };

  const reset = () => {
    setDraft(project.keywords);
    setInput("");
    setError("");
    setNotice("");
  };

  return (
    <div className="rules-workspace">
      <section className="rules-intro">
        <div>
          <span className="eyebrow">识别规则</span>
          <h2>先让该看见的被看见。</h2>
          <p>
            确定性规则引擎全程在本机运行。内置规则按个人、财务、技术、组织等分类管理，你可以按项目启停规则、导入导出离线规则包，并保留可回滚的版本历史。
          </p>
        </div>
        <div className="rules-summary-chips">
          <span>
            <i className="status-dot" /> 内置规则 <strong>{enabledCatalogCount} / {catalog.length}</strong>
          </span>
          <span>
            <i className="status-dot teal" /> 自定义关键词 <strong>{project.keywords.length}</strong>
          </span>
          <span>
            <i className="status-dot sand" /> 当前关键词命中 <strong>{keywordHits}</strong>
          </span>
        </div>
      </section>

      <div className="rules-grid">
        <section className="card keyword-card">
          <header className="step-head">
            <span className="step-index">词</span>
            <div>
              <span className="eyebrow">项目专属词典</span>
              <h3>自定义关键词</h3>
            </div>
            <span className="rule-count-chip">{draft.length} / 200</span>
          </header>
          <p className="step-lead">
            项目代号、产品名、客户简称等不满足固定格式的信息，可以加入这里。关键词按字面匹配，不区分英文大小写。
          </p>

          <div className="keyword-add-row">
            <div className="keyword-input-wrap">
              <Icon name="tag" size={16} />
              <input
                ref={inputRef}
                type="text"
                data-testid="keyword-input"
                value={input}
                maxLength={400}
                placeholder="输入关键词；多个词可用逗号分隔"
                onChange={(event) => {
                  setInput(event.target.value);
                  if (error) setError("");
                  if (notice) setNotice("");
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === "," || event.key === "，") {
                    event.preventDefault();
                    addFromInput();
                  }
                }}
                aria-label="添加自定义关键词"
                aria-invalid={Boolean(error)}
              />
            </div>
            <button
              type="button"
              className="btn btn-ghost add-keyword-button"
              onClick={addFromInput}
              data-testid="keyword-add"
            >
              <Icon name="plus" size={15} /> 添加
            </button>
          </div>
          <div className="keyword-field-foot">
            <span>单个关键词最多 120 个字符，按回车或逗号加入待保存列表</span>
            <span>{Array.from(input).length} 字符</span>
          </div>

          <div className={`keyword-bank ${draft.length === 0 ? "is-empty" : ""}`} data-testid="keyword-bank">
            {draft.length === 0 ? (
              <div className="keyword-empty">
                <span>
                  <Icon name="book" size={24} />
                </span>
                <strong>词典还是空的</strong>
                <p>
                  试着添加「星辰计划」或「启明行动」这类代号。保存后，隐文会重新扫描本项目的所有文件并更新自动命中。
                </p>
              </div>
            ) : (
              draft.map((keyword, index) => (
                <span className="keyword-chip" key={`${keyword}-${index}`} data-testid="keyword-chip">
                  <span>{keyword}</span>
                  <button
                    type="button"
                    aria-label={`移除关键词 ${keyword}`}
                    title="移除"
                    onClick={() => removeKeyword(index)}
                    disabled={saving}
                  >
                    <Icon name="close" size={12} />
                  </button>
                </span>
              ))
            )}
          </div>

          {error && (
            <p className="keyword-error" role="alert" data-testid="keyword-error">
              <Icon name="alert" size={14} /> {error}
            </p>
          )}
          {notice && (
            <p className="keyword-notice" role="status" data-testid="keyword-notice">
              <Icon name="checkCircle" size={15} /> {notice}
            </p>
          )}

          <div className="keyword-save-row">
            <div className="keyword-save-state">
              {dirty ? (
                <>
                  <i className="dirty-dot" /> 有未保存的修改
                </>
              ) : (
                <>
                  <Icon name="check" size={13} /> 与当前生效词典一致
                </>
              )}
            </div>
            <div className="keyword-save-actions">
              {dirty && (
                <button type="button" className="btn btn-quiet btn-small" onClick={reset} disabled={saving}>
                  放弃修改
                </button>
              )}
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => void save()}
                disabled={!dirty || saving}
                data-testid="keywords-save"
              >
                {saving ? <Icon name="loader" size={15} className="spin" /> : <Icon name="check" size={15} />}
                {saving ? "正在重建识别结果…" : "保存并重新识别"}
              </button>
            </div>
          </div>
          <div className="inline-note">
            <Icon name="info" size={15} />
            <span>
              保存词典会重建自动识别的命中项；你手动补标的内容会保留。重建后请回到审阅台检查变化并确认导出。
            </span>
          </div>
        </section>

        <div className="rules-side">
          <section className="card builtin-card">
            <div className="builtin-head">
              <div>
                <span className="eyebrow">开箱即用</span>
                <h3>内置规则引擎</h3>
              </div>
              <span className="enabled-pill">
                <i /> 已启用 {enabledCatalogCount} / {catalog.length}
              </span>
            </div>
            <div className="builtin-list">
              {catalog.map((rule) => (
                <div className={`builtin-row ${rule.enabled ? "" : "is-disabled"}`} key={rule.id}>
                  <span className={`hit-label ${rule.label}`}>{rule.displayLabel}</span>
                  <div className="builtin-row-body">
                    <div>
                      <strong>{rule.id}</strong>
                      <code>{rule.sample}</code>
                      {rule.group === "extended" && <em>{rule.enabled ? "扩展已启用" : "扩展未启用"}</em>}
                    </div>
                    <p>{rule.description}</p>
                  </div>
                </div>
              ))}
            </div>
            <div className="builtin-foot">
              <Icon name="lock" size={13} />
              <span>规则与样例均保存在本地。基础引擎随应用发行；规则包仅携带自定义规则与白名单，匹配过程不接入在线服务。</span>
            </div>
          </section>

          <section className="card boundary-card">
            <div className="boundary-head">
              <span className="boundary-icon">
                <Icon name="scan" size={18} />
              </span>
              <div>
                <h3>识别边界</h3>
                <p>机器先给出候选，最终由你判断。</p>
              </div>
            </div>
            <ul>
              <li>
                <strong>号码校验：</strong>身份证与银行卡号会校验格式或校验位，错误号码可能不会命中，必要时可手动补标。
              </li>
              <li>
                <strong>文本范围：</strong>当前为确定性正则与字面关键词，不做语义推断；人名、地址等未列入词典的内容请人工补充。
                <span>启用扩展后可获得显式标签启发式与本地统计 NER（仅姓名、机构）；自由文本地址、职位等仍需人工复核。</span>
              </li>
              <li>
                <strong>文件范围：</strong>PDF、图片与内嵌位图提供本地 OCR；识别结果取决于清晰度与版式，仍需人工复核；加密文件需要先解除密码保护。
              </li>
            </ul>
          </section>
        </div>
      </div>
      <RulesetManager project={project} onProjectChanged={onRulesetChanged} />
      <AdvancedRulesPanel project={project} onSave={onSaveRules} />
    </div>
  );
}
