"""Build an original fictional slide deck with an isolated local PowerPoint.

Run in a child process; never used on real documents. This is only a demo/test
fixture generator and deliberately contains no third-party template or branding.
"""
from __future__ import annotations

import argparse
from pathlib import Path


def make_pptx(path: Path, legacy: bool = False) -> None:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    app = presentation = None
    try:
        app = win32com.client.DispatchEx("PowerPoint.Application")
        presentation = app.Presentations.Add(WithWindow=False)
        slide = presentation.Slides.Add(1, 12)  # ppLayoutBlank
        box = slide.Shapes.AddTextbox(1, 45, 55, 840, 360)
        frame = box.TextFrame
        frame.WordWrap = True
        frame.TextRange.Text = (
            "项目：星海计划（虚构演示）\r"
            "联系电话：13800138000\r"
            "电子邮箱：lin.xiaolan@example.test\r"
            "合作单位：晨星科技（虚构）"
        )
        frame.TextRange.Font.Name = "Microsoft YaHei"
        frame.TextRange.Font.Size = 26
        presentation.SaveAs(str(path), 1 if legacy else 24)
        presentation.Close()
        presentation = None
    finally:
        if presentation is not None:
            try:
                presentation.Close()
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("dest")
    parser.add_argument("--legacy", action="store_true")
    args = parser.parse_args()
    dest = Path(args.dest).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    make_pptx(dest, legacy=args.legacy)
    return 0 if dest.is_file() and dest.stat().st_size else 2


if __name__ == "__main__":
    raise SystemExit(main())
