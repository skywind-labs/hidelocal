from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .base import EngineError

# Legacy input extension -> modern editable format locally converted and exported.
# DOC/RTF -> DOCX, XLS -> XLSX, and legacy binary PPT -> editable PPTX.
LEGACY_FORMATS: dict[str, str] = {
    "doc": "docx",
    "rtf": "docx",
    "xls": "xlsx",
    "ppt": "pptx",
}


def _worker_command(source: Path, dest: Path, fmt: str) -> list[str]:
    """Build a subprocess command that works both from source and onedir."""
    if getattr(sys, "frozen", False):
        # 冻结包没有原始 .py 文件，且 sys.executable 是应用 exe；同一入口提供
        # 内部短生命周期 Office COM 工作进程模式，不依赖系统 Python。
        return [sys.executable, "__office_worker__", str(source), str(dest), fmt]
    worker = Path(__file__).with_name("legacy_worker.py")
    return [sys.executable, "-X", "utf8", str(worker), str(source), str(dest), fmt]


def convert_legacy_office(source: Path, fmt: str, dest: Path) -> Path:
    """Convert a legacy document to a private modern copy using local desktop Office.

    DOC/RTF -> DOCX (Word), XLS -> XLSX (Excel), legacy PPT -> PPTX (PowerPoint).
    The converted modern copy is analysed by the native safe OOXML engine, so a
    redacted legacy presentation can remain editable rather than only becoming PDF.
    Password-protected files, macro execution and remote conversion are not used.
    The original upload is never changed.
    """

    if os.name != "nt":
        raise EngineError("旧格式本地 Office 转换需在 Windows 桌面环境使用；请先另存为受支持的现代格式后导入")
    env = dict(os.environ)
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            _worker_command(source, dest, fmt),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            env=env,
            creationflags=flags,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        dest.unlink(missing_ok=True)
        raise EngineError("旧格式本地 Office 转换超时；文件可能受保护或存在弹窗，请在本机另存为新格式后重试") from exc
    except OSError as exc:
        raise EngineError("本机 Office 旧格式转换器启动失败") from exc
    if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
        dest.unlink(missing_ok=True)
        raise EngineError("旧格式本地转换未完成；请确认本机 Office 可用、文件未加密且未被保护，或先另存为 PDF/DOCX/XLSX 后重试")
    return dest


def render_office_preview_pdf(source: Path, fmt: str, dest: Path) -> Path:
    """Render a DOCX/XLSX/PPTX copy to a temporary PDF for the local layout viewer.

    Uses the same isolated, read-only desktop Office bridge as legacy conversion.
    The PDF lives only in a caller-owned temporary directory and is never exported,
    indexed or included in mappings.
    """
    if os.name != "nt":
        raise EngineError("原版式预览需在 Windows 桌面环境且本机 Office 可用；请使用文本预览")
    if fmt not in {"docx", "xlsx", "pptx"}:
        raise EngineError("此格式没有本机 Office 版式预览适配器")
    env = dict(os.environ)
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "NO_PROXY": "*"})
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            _worker_command(source, dest, f"preview-{fmt}"),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            env=env,
            creationflags=flags,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        dest.unlink(missing_ok=True)
        raise EngineError("原版式预览超时；可返回文本预览继续校对") from exc
    except OSError as exc:
        raise EngineError("本机 Office 预览转换器启动失败；可使用文本预览") from exc
    if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
        dest.unlink(missing_ok=True)
        raise EngineError("本机 Office 未能生成原版式预览；请确认文件可正常打开，或使用文本预览")
    return dest
