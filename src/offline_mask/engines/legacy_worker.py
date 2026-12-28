"""Isolated local-only converter for legacy binary Office files.

This script uses an installed desktop Word/Excel through COM automation and saves a
modern OOXML copy. It never accesses a network service and never edits the input file.
It is launched in a short-lived child process by ``legacy.py`` so a stuck document
conversion cannot block the API worker indefinitely.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path


def convert(source: Path, dest: Path, fmt: str) -> None:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    app = None
    document = None
    try:
        if fmt in {"preview-docx", "preview-xlsx", "preview-pptx"}:
            # The preview bridge exports a temporary PDF only. Inputs stay read-only,
            # macros/links stay disabled and the output is removed by the caller.
            preview_format = fmt.removeprefix("preview-")
            if preview_format == "docx":
                app = win32com.client.DispatchEx("Word.Application")
                app.Visible = False
                app.DisplayAlerts = 0
                app.AutomationSecurity = 3
                document = app.Documents.Open(
                    str(source), ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False, Visible=False
                )
                # wdExportFormatPDF = 17, wdExportOptimizeForPrint = 0
                document.ExportAsFixedFormat(str(dest), 17, False, 0)
                document.Close(False)
                document = None
            elif preview_format == "xlsx":
                app = win32com.client.DispatchEx("Excel.Application")
                app.Visible = False
                app.DisplayAlerts = False
                app.AskToUpdateLinks = False
                app.EnableEvents = False
                app.AutomationSecurity = 3
                document = app.Workbooks.Open(str(source), UpdateLinks=0, ReadOnly=True)
                # xlTypePDF = 0
                document.ExportAsFixedFormat(0, str(dest))
                document.Close(False)
                document = None
            else:
                app = win32com.client.DispatchEx("PowerPoint.Application")
                try:
                    app.DisplayAlerts = 1
                    app.AutomationSecurity = 3
                except Exception:
                    pass
                document = app.Presentations.Open(str(source), ReadOnly=True, Untitled=False, WithWindow=False)
                document.SaveAs(str(dest), 32)  # ppSaveAsPDF
                document.Close()
                document = None
        elif fmt in {"doc", "rtf"}:
            app = win32com.client.DispatchEx("Word.Application")
            app.Visible = False
            app.DisplayAlerts = 0
            app.AutomationSecurity = 3  # msoAutomationSecurityForceDisable: never run macros
            try:
                app.Options.SaveInterval = 0
            except Exception:
                pass
            document = app.Documents.Open(
                str(source), ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False, Visible=False
            )
            # wdFormatXMLDocument = 12 (docx), wdDoNotSaveChanges = 0
            document.SaveAs2(str(dest), FileFormat=12)
            document.Close(False)
            document = None
        elif fmt == "xls":
            app = win32com.client.DispatchEx("Excel.Application")
            app.Visible = False
            app.DisplayAlerts = False
            app.AskToUpdateLinks = False
            app.EnableEvents = False
            app.AutomationSecurity = 3
            document = app.Workbooks.Open(str(source), UpdateLinks=0, ReadOnly=True)
            # xlOpenXMLWorkbook = 51 (xlsx). Values and formulas are kept; macros are not.
            document.SaveAs(str(dest), FileFormat=51)
            document.Close(False)
            document = None
        elif fmt in {"ppt", "pptx"}:
            app = win32com.client.DispatchEx("PowerPoint.Application")
            # PowerPoint refuses Visible=False on some builds. DispatchEx + WithWindow=False
            # keeps automation in its own process without stealing the user's presentation.
            try:
                app.DisplayAlerts = 1  # ppAlertsNone
            except Exception:
                pass
            try:
                app.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
            except Exception:
                pass
            # Open read-only, without an interactive window. Legacy PPT is saved as
            # macro-free Open XML Presentation so the native PptxEngine can redact
            # editable text; the explicit pptx value keeps the legacy PDF entrypoint.
            document = app.Presentations.Open(str(source), ReadOnly=True, Untitled=False, WithWindow=False)
            document.SaveAs(str(dest), 24 if fmt == "ppt" else 32)  # 24=ppSaveAsOpenXMLPresentation, 32=ppSaveAsPDF
            document.Close()
            document = None
        else:
            raise ValueError("unsupported legacy format")
    finally:
        if document is not None:
            try:
                document.Close(False)
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        # 短生命周期进程退出时由 Windows 释放 COM；显式反初始化曾触发 0x800706be 噪声。


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source")
    parser.add_argument("dest")
    parser.add_argument("fmt", choices=["doc", "rtf", "xls", "ppt", "pptx", "preview-docx", "preview-xlsx", "preview-pptx"])
    args = parser.parse_args()
    source, dest = Path(args.source).resolve(), Path(args.dest).resolve()
    convert(source, dest, args.fmt)
    if not dest.is_file() or dest.stat().st_size == 0:
        return 2
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
