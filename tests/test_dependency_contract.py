from __future__ import annotations

import re
import sys
import tomllib
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement

from offline_mask.engines import pdf as pdf_engine
from offline_mask.engines.legacy import _worker_command


APP_ROOT = Path(__file__).resolve().parents[1]


def _name(requirement: Requirement) -> str:
    return re.sub(r"[-_.]+", "-", requirement.name).lower()


def _declared_requirements() -> tuple[list[Requirement], list[Requirement]]:
    project = tomllib.loads((APP_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pyproject = [Requirement(item) for item in project["project"]["dependencies"]]
    requirements = []
    for raw in (APP_ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            requirements.append(Requirement(line))
    return pyproject, requirements


def test_declared_runtime_dependencies_agree_between_manifest_files():
    pyproject, requirements = _declared_requirements()
    declared = {_name(item): item for item in pyproject}
    listed = {_name(item): item for item in requirements}
    assert set(declared) <= set(listed)
    for name, item in declared.items():
        assert str(item.specifier) == str(listed[name].specifier), name
        assert item.marker == listed[name].marker, name


def test_rapidocr_declaration_accepts_the_verified_installed_version():
    pyproject, requirements = _declared_requirements()
    installed = metadata.version("rapidocr-onnxruntime")
    for manifest in (pyproject, requirements):
        declared = next(item for item in manifest if _name(item) == "rapidocr-onnxruntime")
        assert declared.specifier.contains(installed, prereleases=False), (declared, installed)
        assert declared.specifier.contains("1.2.3", prereleases=False)


def test_ocr_engine_label_comes_from_installed_metadata(monkeypatch):
    monkeypatch.setattr(pdf_engine, "_rapidocr_engine", lambda: object())
    installed = metadata.version("rapidocr-onnxruntime")
    assert pdf_engine._ocr_engine_label() == f"rapidocr-onnxruntime-{installed}-local"

    monkeypatch.setattr(pdf_engine, "_rapidocr_engine", lambda: None)
    assert pdf_engine._ocr_engine_label() == "unavailable"


def test_office_worker_command_uses_source_script_or_frozen_entry(monkeypatch):
    source, dest = Path("source.docx"), Path("dest.pdf")
    from_source = _worker_command(source, dest, "preview-docx")
    assert from_source[0] == sys.executable
    assert from_source[1:3] == ["-X", "utf8"]
    assert from_source[-3:] == [str(source), str(dest), "preview-docx"]
    assert from_source[3].endswith("legacy_worker.py")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    from_bundle = _worker_command(source, dest, "doc")
    assert from_bundle == [
        sys.executable, "__office_worker__", str(source), str(dest), "doc",
    ]
