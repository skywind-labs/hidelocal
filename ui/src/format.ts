import type { SupportedFormat } from "./types";

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10240 ? 1 : 0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatClock(iso: string | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function formatLongDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "long",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function formatLabel(format: SupportedFormat | string): string {
  return format.toUpperCase();
}

// 旧版 Office 在服务端经本机 Office 转换后进入同一审阅/物理脱敏链路。
// PPT/PPTX 会导出为脱敏 PDF，不承诺保留可编辑演示文稿。
export const SUPPORTED_IMPORT_FORMATS = [
  "pdf", "docx", "xlsx", "txt", "md", "csv", "png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp", "gif", "doc", "rtf", "xls", "ppt", "pptx",
] as const;

export function isSupportedFile(name: string): boolean {
  const dot = name.lastIndexOf(".");
  if (dot < 0) return false;
  return (SUPPORTED_IMPORT_FORMATS as readonly string[]).includes(name.slice(dot + 1).toLowerCase());
}

export function sourceLabel(source: string): string {
  if (source === "manual") return "手动补标";
  if (source === "project_rule") return "项目关键词";
  if (source === "builtin") return "内置规则";
  return "规则命中";
}

/** JS 的 Selection 使用 UTF-16 偏移，后端以 Unicode 码点计数。 */
export function utf16ToCodePointOffset(text: string, utf16Offset: number): number {
  return Array.from(text.slice(0, utf16Offset)).length;
}
