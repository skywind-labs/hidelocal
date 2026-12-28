import { useEffect, useState } from "react";
import { ApiError, getRecordPreview, getRecordPreviewOverlay } from "../api";
import type { PreviewBox, PreviewOverlay } from "../types";
import { Icon } from "./Icons";

interface LayoutPreviewProps {
  projectId: string;
  recordId: string;
  onBack: () => void;
}

export function LayoutPreview({ projectId, recordId, onBack }: LayoutPreviewProps) {
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [overlay, setOverlay] = useState<PreviewOverlay | null>(null);
  const [overlayError, setOverlayError] = useState(false);
  const [overlayEnabled, setOverlayEnabled] = useState(true);
  const [selectedHitId, setSelectedHitId] = useState<string | null>(null);

  useEffect(() => {
    setPage(1);
    setPages(1);
    setImageUrl(null);
    setError(null);
    setOverlay(null);
    setOverlayError(false);
    setSelectedHitId(null);
  }, [recordId]);

  useEffect(() => {
    setSelectedHitId(null);
  }, [page, overlayEnabled]);

  useEffect(() => {
    const controller = new AbortController();
    let objectUrl: string | null = null;
    let active = true;
    setLoading(true);
    setError(null);
    setImageUrl(null);
    void getRecordPreview(projectId, recordId, page, controller.signal)
      .then((result) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(result.blob);
        setImageUrl(objectUrl);
        setPage(result.page);
        setPages(result.pages);
      })
      .catch((reason: unknown) => {
        if (!active || (reason instanceof DOMException && reason.name === "AbortError")) return;
        setError(reason instanceof ApiError ? reason.message : "原版式预览未能生成，请使用文本预览");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [projectId, recordId, page, attempt]);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setOverlay(null);
    setOverlayError(false);
    void getRecordPreviewOverlay(projectId, recordId, page, controller.signal)
      .then((result) => {
        if (active) setOverlay(result);
      })
      .catch((reason: unknown) => {
        if (!active || (reason instanceof DOMException && reason.name === "AbortError")) return;
        setOverlayError(true);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [projectId, recordId, page, attempt]);

  const selectedBox: PreviewBox | null =
    overlayEnabled && overlay ? overlay.boxes.find((box) => box.hitId === selectedHitId) ?? null : null;

  const hitSummary = (box: PreviewBox): string => {
    if (!box.accepted) return "已取消脱敏";
    if (box.mode === "partial") return "部分遮蔽（保留首尾）";
    if (box.mode === "full") return "完全掩码";
    if (box.mode === "blank") return "直接删除";
    return box.alias || "代号替换";
  };

  return (
    <div className="layout-preview" data-testid="layout-preview">
      <div className="layout-preview-bar">
        <div className="layout-preview-title">
          <Icon name="image" size={15} />
          <strong>原始版式预览</strong>
          <span>本机只读画面</span>
        </div>
        <div className="layout-preview-tools">
          {overlay?.supported && overlay.boxes.length > 0 && (
            <button
              type="button"
              className={`layout-overlay-toggle ${overlayEnabled ? "is-active" : ""}`}
              aria-pressed={overlayEnabled}
              onClick={() => setOverlayEnabled((value) => !value)}
              data-testid="layout-overlay-toggle"
            >
              {overlayEnabled ? "隐藏定位框" : "显示定位框"} · {overlay.locatedHits}
            </button>
          )}
          {overlay?.supported && overlay.boxes.length === 0 && (
            <span className="layout-overlay-hint" data-testid="layout-overlay-empty">本页没有可定位的命中</span>
          )}
          {overlay && !overlay.supported && (
            <span className="layout-overlay-hint" data-testid="layout-overlay-unsupported" title="命中定位层当前支持含文字层的 PDF、扫描 PDF 与常见位图；Office 转换页只显示原版式画面。">
              本格式仅显示原版式画面
            </span>
          )}
          {overlayError && (
            <span className="layout-overlay-hint is-error">定位层读取未完成，原版式画面不受影响</span>
          )}
          <div className="layout-preview-pages" aria-label="预览翻页">
            <button
              type="button"
              className="btn btn-ghost btn-small"
              disabled={loading || page <= 1}
              onClick={() => setPage((value) => Math.max(1, value - 1))}
              aria-label="上一页"
            >
              <span style={{ display: "inline-flex", transform: "rotate(180deg)" }}><Icon name="chevronRight" size={14} /></span>
            </button>
            <span data-testid="layout-page-label">第 {page} / {pages} 页</span>
            <button
              type="button"
              className="btn btn-ghost btn-small"
              disabled={loading || page >= pages}
              onClick={() => setPage((value) => Math.min(pages, value + 1))}
              aria-label="下一页"
            >
              <Icon name="chevronRight" size={14} />
            </button>
          </div>
        </div>
      </div>
      <div className="layout-preview-stage">
        {loading && (
          <div className="layout-preview-state" role="status">
            <Icon name="loader" size={22} className="spin" />
            <strong>正在本机渲染原版式…</strong>
            <span>文档只在本机处理，不上传到外部服务。</span>
          </div>
        )}
        {!loading && error && (
          <div className="layout-preview-state is-error" role="alert">
            <Icon name="alert" size={22} />
            <strong>暂时没有可视化画面</strong>
            <span>{error}</span>
            <div className="layout-preview-actions">
              <button type="button" className="btn btn-ghost btn-small" onClick={onBack}>回到文本校对</button>
              <button type="button" className="btn btn-ghost btn-small" onClick={() => setAttempt((value) => value + 1)}>
                <Icon name="refresh" size={13} /> 重试
              </button>
            </div>
          </div>
        )}
        {!loading && !error && imageUrl && (
          <div className="layout-preview-canvas">
            <img
              src={imageUrl}
              alt={`原始文件第 ${page} 页版式预览`}
              data-testid="layout-preview-image"
              draggable={false}
            />
            {overlayEnabled && overlay?.supported && overlay.boxes.length > 0 && (
              <div className="layout-preview-overlays" data-testid="layout-overlay-layer" aria-label="当前页命中定位层">
                {overlay.boxes.map((box, index) => (
                  <button
                    key={`${box.hitId}-${index}`}
                    type="button"
                    className={`layout-hit-box ${box.accepted ? "is-accepted" : "is-rejected"} ${box.hitId === selectedHitId ? "is-selected" : ""}`}
                    style={{
                      left: `${box.x * 100}%`,
                      top: `${box.y * 100}%`,
                      width: `${box.width * 100}%`,
                      height: `${box.height * 100}%`,
                    }}
                    aria-label={`${box.label}：${hitSummary(box)}`}
                    aria-pressed={box.hitId === selectedHitId}
                    title={`${box.label} · ${hitSummary(box)}`}
                    data-testid="layout-hit-box"
                    data-hit-id={box.hitId}
                    data-accepted={box.accepted ? "true" : "false"}
                    onClick={() => setSelectedHitId((current) => current === box.hitId ? null : box.hitId)}
                  >
                    <span>{box.accepted ? box.label : "已取消"}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
      {selectedBox && (
        <div className="layout-preview-hitcard" role="status" data-testid="layout-hit-card">
          <div className="layout-hitcard-main">
            <Icon name="shield" size={14} />
            <strong>{selectedBox.label}</strong>
            <span className={selectedBox.accepted ? "is-accepted" : "is-rejected"}>{hitSummary(selectedBox)}</span>
            {selectedBox.manual && <em>人工补标</em>}
            <code>{selectedBox.hitId}</code>
          </div>
          {selectedBox.note && <p>审阅备注：{selectedBox.note}</p>}
          <button type="button" className="layout-hitcard-close" onClick={() => setSelectedHitId(null)} aria-label="关闭定位详情">
            关闭
          </button>
        </div>
      )}
      <p className="layout-preview-note">
        <Icon name="shield" size={13} />
        此处显示的是上传原件，不是脱敏副本。画面与定位框只在当前页面内存中存在，不写入导出文件、代号映射或审计日志；定位框仅辅助回查，补标与导出请在“文本校对”中完成。
      </p>
    </div>
  );
}
