# -*- mode: python ; coding: utf-8 -*-
"""Reproducible portable build without bundled OCR/ML runtimes.

Build from app/:
    python -m PyInstaller --noconfirm --clean packaging/docmask-basic.spec
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules


app_dir = Path(SPECPATH).resolve().parent
src_dir = app_dir / "src"

datas = [
    (str(app_dir / "ui" / "dist"), "ui/dist"),
    (
        str(src_dir / "offline_mask" / "detectors" / "stat_ner_model.json"),
        "offline_mask/detectors",
    ),
]

# offline_mask 含有懒加载/按格式分发的引擎；显式收集，避免漏掉运行时导入。
hiddenimports = collect_submodules("offline_mask") + [
    "offline_mask.engines.legacy_worker",
    "win32crypt",
    "cffi",
    "_cffi_backend",
    "pythoncom",
    "pywintypes",
    "win32com",
    "win32com.client",
]

# 基础包保留文档解析、规则、加密、轻量本地统计 NER 与界面；OCR/大数值栈
# 作为可选高级组件单独安装。懒加载点已处理 ImportError/不可用状态。
excludes = [
    "rapidocr_onnxruntime",
    "onnxruntime",
    "cv2",
    "numpy",
    "scipy",
    "sympy",
    "torch",
    "paddle",
    "paddlepaddle",
    "transformers",
    "matplotlib",
    "pandas",
    "pytest",
    "IPython",
    "tkinter",
    "PyQt5",
    "mypy",
    "mypy_extensions",
    "watchfiles",
    "httptools",
    "websockets",
    "wsproto",
    "nacl",
    "bcrypt",
    "zmq",
    "paramiko",
    "tornado",
    "psutil",
    "yaml",
    "lz4",
]

a = Analysis(
    [str(app_dir / "packaging" / "portable_entry.py")],
    pathex=[str(app_dir), str(src_dir)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

# PyMuPDF 的 wheel 带有整套版面分析 ONNX 资源、C 头文件和静态库，
# 以及仅用于可选字体/渲染后端的 ICU/OpenGL DLL；基础脱敏仅用核心
# PDF 解析、渲染和 redaction API。过滤这些未使用资源，避免虚增百余 MB。
_EXCLUDED_DEST_PREFIXES = (
    "pymupdf/layout/",
    "pymupdf/mupdf-devel/",
)
_EXCLUDED_ROOT_BINARIES = {
    "icudt73.dll",
    "icuin73.dll",
    "icuuc73.dll",
    "opengl32sw.dll",
    "libegl.dll",
    "libglesv2.dll",
}


def _wanted(entry) -> bool:
    dest = entry[0].replace("\\", "/").lower()
    return not (
        dest.startswith(_EXCLUDED_DEST_PREFIXES)
        or dest in _EXCLUDED_ROOT_BINARIES
    )


a.binaries = [entry for entry in a.binaries if _wanted(entry)]
a.datas = [entry for entry in a.datas if _wanted(entry)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="docmask-basic",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="docmask-basic",
)
