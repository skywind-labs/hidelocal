/** 代号还原的本地批量输入限制；文本只在本机浏览器与本机回环服务之间流转。 */
export const MAX_RESTORE_CHARS = 20_000_000;
export const MAX_TEXT_FILE_BYTES = 60_000_000;
export const MAX_BATCH_ITEMS = 50;

export const TEXT_FILE_ACCEPT =
  ".txt,.md,.markdown,.csv,.tsv,.json,.jsonl,.log,.yaml,.yml,.xml,.htm,.html,text/plain,text/markdown,text/csv,application/json";

const TEXT_EXTENSIONS = new Set([
  "txt",
  "md",
  "markdown",
  "csv",
  "tsv",
  "json",
  "jsonl",
  "log",
  "yaml",
  "yml",
  "xml",
  "htm",
  "html",
]);

export class TextImportError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "TextImportError";
  }
}

export function formatRestoreChars(count: number): string {
  return `${count.toLocaleString("zh-CN")} 字符`;
}

export function isSupportedTextFile(file: File): boolean {
  const dot = file.name.lastIndexOf(".");
  const extension = dot >= 0 ? file.name.slice(dot + 1).toLowerCase() : "";
  return TEXT_EXTENSIONS.has(extension) || file.type.startsWith("text/") || file.type === "application/json";
}

export function restoredDownloadName(baseName: string, fallback: string): string {
  const compact = baseName.trim().replace(/[\\/:*?"<>|\u0000-\u001f]/g, "_").slice(0, 120);
  return `${compact || fallback}.restored.txt`;
}

function decodeUtf16(bytes: Uint8Array, littleEndian: boolean): string {
  if (bytes.length % 2 !== 0) {
    throw new TextImportError("UTF-16 文本字节数不完整，文件可能已损坏。");
  }
  let normalized = bytes;
  if (!littleEndian) {
    normalized = new Uint8Array(bytes.length);
    for (let index = 0; index < bytes.length; index += 2) {
      normalized[index] = bytes[index + 1];
      normalized[index + 1] = bytes[index];
    }
  }
  try {
    return new TextDecoder("utf-16le", { fatal: true }).decode(normalized);
  } catch {
    throw new TextImportError("UTF-16 文本解码失败，文件可能已损坏。");
  }
}

/**
 * 仅解码本地纯文本：带 BOM 的 UTF-16、UTF-8、回退 GB18030。
 * 不尝试解析 DOCX/XLSX/PDF 等二进制容器；含 NUL 的内容按二进制拒绝。
 */
export async function decodeLocalTextFile(file: File): Promise<{ text: string; encoding: string }> {
  if (!isSupportedTextFile(file)) {
    throw new TextImportError("不是支持的文本类型；请选择 TXT、MD、CSV、JSON、LOG、YAML、XML 或 HTML 文件。");
  }
  if (file.size === 0) {
    throw new TextImportError("文件为空，没有可还原的文本。");
  }
  if (file.size > MAX_TEXT_FILE_BYTES) {
    throw new TextImportError("文件超过 60 MB 的本地文本读取上限，请拆分后再导入。");
  }
  let bytes: Uint8Array;
  try {
    bytes = new Uint8Array(await file.arrayBuffer());
  } catch {
    throw new TextImportError("读取本地文件失败，文件可能已被移动或没有访问权限。");
  }

  let text: string;
  let encoding: string;
  if (bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) {
    encoding = "UTF-8 BOM";
    try {
      text = new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(3));
    } catch {
      throw new TextImportError("UTF-8 文本解码失败，文件可能已损坏。");
    }
  } else if (bytes.length >= 2 && bytes[0] === 0xff && bytes[1] === 0xfe) {
    encoding = "UTF-16 LE";
    text = decodeUtf16(bytes.subarray(2), true);
  } else if (bytes.length >= 2 && bytes[0] === 0xfe && bytes[1] === 0xff) {
    encoding = "UTF-16 BE";
    text = decodeUtf16(bytes.subarray(2), false);
  } else {
    try {
      text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      encoding = "UTF-8";
    } catch {
      try {
        text = new TextDecoder("gb18030", { fatal: true }).decode(bytes);
        encoding = "GB18030";
      } catch {
        throw new TextImportError("无法识别文本编码；请另存为 UTF-8、带 BOM 的 UTF-16 或 GB18030 后重试。");
      }
    }
  }

  if (text.includes("\u0000")) {
    throw new TextImportError("文件包含二进制空字节，已按非纯文本跳过。");
  }
  if (!text.trim()) {
    throw new TextImportError("文件只含空白字符，没有可还原的文本。");
  }
  if (text.length > MAX_RESTORE_CHARS) {
    throw new TextImportError("解码后超过单批 20,000,000 字符上限，请拆分后再导入。");
  }
  return { text, encoding };
}
