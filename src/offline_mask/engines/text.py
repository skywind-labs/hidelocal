"""TXT / Markdown / CSV 的原生字节重写引擎（不经过云服务）。

三种格式都按原编码、原 BOM、原换行重写。TXT/MD 作为完整文本处理；CSV 在解析后按原始
记录布局逐字符重写，导出后重新解析并比较列数，拒绝破坏表格结构的替换。
"""
from __future__ import annotations

import csv
import io
from pathlib import Path

from ..domain.contracts import Extraction, Unit
from ..domain.errors import UnsupportedDocumentError
from .base import EngineError, RedactionEdit, apply_text_edits, copy_file_private


def _decode_payload(data: bytes) -> tuple[str, str, bytes]:
    if data.startswith(b"\xef\xbb\xbf"):
        try:
            return data[3:].decode("utf-8"), "utf-8-sig", b"\xef\xbb\xbf"
        except UnicodeDecodeError as exc:
            raise EngineError("UTF-8（BOM）文本解码失败") from exc
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        bom = data[:2]
        try:
            text = data[2:].decode("utf-16-le" if bom == b"\xff\xfe" else "utf-16-be")
        except UnicodeDecodeError as exc:
            raise EngineError("UTF-16 文本解码失败或已损坏") from exc
        return text, "utf-16-le" if bom == b"\xff\xfe" else "utf-16-be", bom
    for encoding in ("utf-8", "gb18030"):
        try:
            text = data.decode(encoding)
            if "\x00" in text:
                raise EngineError("文本包含二进制空字节")
            return text, encoding, b""
        except UnicodeDecodeError:
            continue
    raise EngineError("无法识别文本编码；支持 UTF-8、UTF-16（带 BOM）与 GB18030")


def _encode_payload(text: str, encoding: str, bom: bytes) -> bytes:
    try:
        return bom + text.encode(encoding)
    except UnicodeEncodeError as exc:
        raise EngineError("替换文本无法用原文件编码保存") from exc


class TextEngine:
    formats = ("txt", "md", "csv")

    def __init__(self, fmt: str):
        self.fmt = fmt

    def _read(self, path: Path) -> tuple[str, str, bytes]:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise EngineError("无法读取文本文件") from exc
        if len(raw) > 100 * 1024 * 1024:
            raise EngineError("文本文件超过 100 MB 上限")
        text, enc, bom = _decode_payload(raw)
        return text, enc, bom

    def _csv_shape(self, text: str) -> list[int]:
        try:
            rows = list(csv.reader(io.StringIO(text, newline="")))
        except csv.Error as exc:
            raise EngineError("CSV 引号或列结构损坏") from exc
        if len(rows) > 200_000:
            raise EngineError("CSV 行数超过本地处理上限")
        return [len(r) for r in rows]

    def extract(self, path: Path, *, display_name: str = "") -> Extraction:
        text, enc, _ = self._read(path)
        warnings: list[str] = []
        coverage = {"encoding": enc, "nativeRewrite": True}
        if self.fmt == "csv":
            shape = self._csv_shape(text)
            coverage["rows"] = len(shape)
            warnings.append("CSV 将按纯文本单元格内容重写，不计算公式、不执行宏；公式前导符不做自动改写。")
            if "=" in text[:2000]:
                warnings.append("CSV 含公式样式文本；导出后请用目标软件确认未改变公式语义。")
        elif self.fmt == "md":
            warnings.append("Markdown 的原文、链接目标、HTML 注释与可见文本均随全文重写；不渲染执行脚本。")
        else:
            warnings.append("TXT 按原字节编码与换行重写。")
        return Extraction(format=self.fmt, adapter=f"{self.fmt}-native-v1", units=[Unit(id=f"{self.fmt}:0", kind="text", label=display_name or f"文本 ({enc})", text=text)], warnings=warnings, coverage=coverage)

    def render(self, source: Path, dest: Path, *, edits_by_unit: dict[str, list[RedactionEdit]]) -> None:
        text, enc, bom = self._read(source)
        unknown = set(edits_by_unit) - {f"{self.fmt}:0"}
        if unknown:
            raise EngineError("文本脱敏计划包含未知单元")
        rewritten = apply_text_edits(text, edits_by_unit.get(f"{self.fmt}:0", []))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(_encode_payload(rewritten, enc, bom))
        try:
            import os
            os.chmod(dest, 0o600)
        except OSError:
            pass

    def verify(self, source: Path, dest: Path, *, originals: list[str], expected_units: dict[str, str], allowed_originals: dict[str, int] | None = None) -> None:
        source_text, enc, _ = self._read(source)
        try:
            out_text, out_enc, _ = _decode_payload(dest.read_bytes())
        except EngineError as exc:
            raise EngineError("导出文本无法重新解码") from exc
        expected = expected_units.get(f"{self.fmt}:0", "")
        if out_text != expected:
            raise EngineError("导出文本与经审阅的预期内容不一致")
        if out_enc != enc:
            raise EngineError("导出文本编码发生变化")
        if self.fmt == "csv" and self._csv_shape(out_text) != self._csv_shape(source_text):
            raise EngineError("脱敏改写了 CSV 行列结构")
        visible = "\n".join(expected_units.values())
        # 对不在预期可见文本中的原值做原始字节扫描，覆盖 UTF-8/UTF-16 与 GB18030。
        raw = dest.read_bytes()
        for original in originals:
            if not original or original in visible:
                continue
            encodings = {original.encode("utf-8"), original.encode("utf-16-le"), original.encode("gb18030", errors="ignore")}
            if any(blob and blob in raw for blob in encodings):
                raise EngineError("导出文本字节中仍残留未授权的原始敏感值")
        if allowed_originals is not None:
            for value, expected_count in allowed_originals.items():
                # 人工取消的是单处命中：保留的原文次数必须恰好等于审阅决定。
                # 少一次说明误改了用户明确保留的内容，多一次说明已接受的命中仍泄漏。
                if out_text.count(value) != expected_count:
                    raise EngineError("导出文本校验未通过：保留的原文数量与审阅决定不一致")
