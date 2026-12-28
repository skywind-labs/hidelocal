import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { ApiError, restoreLocalFile } from "../api";
import { Icon } from "./Icons";

interface FileRestoreRow {
  id: string;
  name: string;
  status: "working" | "done" | "error";
  replaced?: number;
  usedAliases?: number;
  blob?: Blob;
  url?: string;
  error?: string;
}

const ACCEPT = ".docx,.xlsx,.pptx,.txt,.md,.csv";
const MAX_FILE = 100 * 1024 * 1024;

export function FileRestorePanel({ projectId, exportId }: { projectId: string; exportId: string }) {
  const [rows, setRows] = useState<FileRestoreRow[]>([]);
  const seq = useRef(0);
  const urls = useRef<Set<string>>(new Set());
  useEffect(() => () => { for (const url of urls.current) URL.revokeObjectURL(url); urls.current.clear(); }, [projectId]);
  useEffect(() => { setRows([]); }, [projectId]);

  const choose = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    event.target.value = "";
    for (const file of files) {
      const id = `file-restore-${++seq.current}`;
      const name = file.name;
      const suffix = name.includes(".") ? `.${name.split(".").pop()!.toLowerCase()}` : "";
      if (!ACCEPT.split(",").includes(suffix)) continue;
      if (file.size > MAX_FILE) {
        setRows((old) => [...old, { id, name, status: "error", error: "文件超过 100 MB 上限" }]);
        continue;
      }
      setRows((old) => [...old, { id, name, status: "working" }]);
      try {
        const restored = await restoreLocalFile(projectId, file, "", exportId);
        const url = URL.createObjectURL(restored.blob);
        urls.current.add(url);
        setRows((old) => old.map((row) => row.id === id ? {
          ...row, status: "done", replaced: restored.replaced, usedAliases: restored.usedAliases, blob: restored.blob, url,
        } : row));
      } catch (error) {
        setRows((old) => old.map((row) => row.id === id ? {
          ...row, status: "error", error: error instanceof ApiError ? error.message : "本机文件还原失败",
        } : row));
      }
    }
  };
  return (
    <section className="file-restore-panel" data-testid="file-restore-panel">
      <div className="file-restore-head">
        <div><span className="eyebrow">文档带回</span><h4>整份文件按代号还原</h4></div>
        <label className="btn btn-ghost btn-small file-restore-pick">
          <Icon name="upload" size={14} /> 选择含代号的文档
          <input type="file" multiple accept={ACCEPT} onChange={(e) => void choose(e)} data-testid="restore-file-input" />
        </label>
      </div>
      <p className="file-restore-hint">支持 TXT、MD、CSV、DOCX、XLSX 与原生 PPTX，单文件不超过 100 MB。以副本返回，只替换所选导出中可逆的代号；原件不变。</p>
      {rows.length > 0 && <div className="file-restore-list">
        {rows.map((row) => (
          <div className={`file-restore-row is-${row.status}`} key={row.id} data-testid="restore-file-row">
            <div className="file-restore-meta">
              <strong title={row.name}>{row.name}</strong>
              {row.status === "working" && <small><Icon name="loader" size={13} className="spin" /> 正在本机还原…</small>}
              {row.status === "done" && <small><Icon name="checkCircle" size={13} /> 已还原 {row.replaced} 处代号 · {row.usedAliases} 个实体</small>}
              {row.status === "error" && <small role="alert"><Icon name="alert" size={13} /> {row.error}</small>}
            </div>
            {row.status === "done" && row.url && (
              <a className="btn btn-ghost btn-small" href={row.url} download={restoredName(row.name)} data-testid="restore-file-download">
                <Icon name="download" size={14} /> 下载还原副本
              </a>
            )}
          </div>
        ))}
      </div>}
    </section>
  );
}

function restoredName(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? `${name.slice(0, dot)}.restored.${name.slice(dot + 1)}` : `${name}.restored`;
}
