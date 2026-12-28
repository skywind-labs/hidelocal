import { useEffect, useRef, useState } from "react";
import type { ProjectSummary } from "../types";
import { formatLongDate } from "../format";
import { BrandMark } from "./BrandMark";
import { Icon } from "./Icons";

interface SidebarProps {
  projects: ProjectSummary[];
  activeId: string | null;
  disabled: boolean;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onOpen: (id: string) => void;
  onCreate: (name?: string) => Promise<boolean>;
}

export function Sidebar({
  projects,
  activeId,
  disabled,
  mobileOpen,
  onCloseMobile,
  onOpen,
  onCreate,
}: SidebarProps) {
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (showCreate) inputRef.current?.focus();
  }, [showCreate]);

  const openCreate = () => {
    setShowCreate(true);
    setError("");
  };

  const commitCreate = async () => {
    if (creating) return;
    setCreating(true);
    setError("");
    const ok = await onCreate(name.trim() || undefined);
    setCreating(false);
    if (ok) {
      setName("");
      setShowCreate(false);
    } else {
      setError("创建未完成，请检查本地服务后重试");
    }
  };

  return (
    <>
      <div
        className={`sidebar-backdrop ${mobileOpen ? "is-visible" : ""}`}
        onClick={onCloseMobile}
        aria-hidden="true"
      />
      <aside className={`sidebar ${mobileOpen ? "is-open" : ""}`} aria-label="项目与导航">
        <div className="sidebar-brand">
          <BrandMark size={42} />
          <div className="brand-copy">
            <div className="brand-name-row">
              <strong>隐文</strong>
              <span>LOCAL</span>
            </div>
            <p>离线文档脱敏工作台</p>
          </div>
          <button type="button" className="sidebar-close" aria-label="关闭项目侧栏" onClick={onCloseMobile}>
            <Icon name="close" size={18} />
          </button>
        </div>

        <div className="sidebar-section-head">
          <span>我的项目</span>
          <button
            type="button"
            className="new-project-trigger"
            onClick={openCreate}
            disabled={disabled}
            data-testid="new-project-trigger"
          >
            <Icon name="plus" size={14} /> 新建
          </button>
        </div>

        {showCreate && (
          <div className="new-project-form" data-testid="new-project-form">
            <label htmlFor="new-project-name">项目名称</label>
            <div className="new-project-input-row">
              <input
                ref={inputRef}
                id="new-project-name"
                data-testid="new-project-name"
                value={name}
                maxLength={80}
                placeholder="如：供应链协议审阅"
                disabled={creating}
                onChange={(event) => {
                  setName(event.target.value);
                  if (error) setError("");
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    void commitCreate();
                  } else if (event.key === "Escape") {
                    setShowCreate(false);
                    setName("");
                    setError("");
                  }
                }}
              />
              <button
                type="button"
                className="btn btn-primary btn-tiny"
                onClick={() => void commitCreate()}
                disabled={creating}
                data-testid="create-project-button"
              >
                {creating ? <Icon name="loader" size={13} className="spin" /> : "创建"}
              </button>
            </div>
            <p className={error ? "form-error" : "form-hint"}>
              {error || "名称留空时，会自动生成带日期的项目名。"}
            </p>
          </div>
        )}

        <div className="project-list" data-testid="project-list">
          {projects.length === 0 ? (
            <div className="project-list-empty">
              <span>
                <Icon name="layers" size={20} />
              </span>
              <strong>还没有项目</strong>
              <p>每个项目拥有独立的文件、代号与导出记录。</p>
              {!showCreate && (
                <button type="button" className="btn btn-ghost btn-small" onClick={openCreate}>
                  <Icon name="plus" size={14} /> 新建第一个项目
                </button>
              )}
            </div>
          ) : (
            projects.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`project-item ${activeId === item.id ? "is-active" : ""}`}
                onClick={() => onOpen(item.id)}
                disabled={disabled}
                data-testid={`project-item-${item.id}`}
                title={item.name}
              >
                <span className="project-item-mark">
                  {activeId === item.id ? <Icon name="shield" size={17} /> : <Icon name="file" size={17} />}
                </span>
                <span className="project-item-body">
                  <strong>{item.name}</strong>
                  <small>
                    {item.stats.files} 个文件 · {item.stats.accepted} 处已脱敏
                  </small>
                  <em>创建于 {formatLongDate(item.createdAt)}</em>
                </span>
                {activeId === item.id && <span className="project-item-dot" aria-label="当前项目" />}
              </button>
            ))
          )}
        </div>

        <div className="sidebar-foot">
          <div className="local-vault-card">
            <span className="vault-icon">
              <Icon name="shield" size={18} />
            </span>
            <div>
              <strong>仅保存在此设备</strong>
              <p>零云端 · 零遥测 · 离线可用</p>
            </div>
          </div>
          <p className="sidebar-version">隐文 LOCAL · P0 · 本机原型</p>
        </div>
      </aside>
    </>
  );
}
