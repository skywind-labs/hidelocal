from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from offline_mask.web.app import create_app


pytestmark = pytest.mark.skipif(
    os.name != "nt" or os.environ.get("OFFLINE_MASK_TEST_OFFICE") != "1",
    reason="需要本机 Office COM；设置 OFFLINE_MASK_TEST_OFFICE=1 后运行",
)


def _make_legacy_fixtures(root: Path) -> tuple[Path, Path]:
    from docx import Document
    from openpyxl import Workbook
    import pythoncom
    import win32com.client

    src_docx, src_xlsx = root / "seed.docx", root / "seed.xlsx"
    d = Document()
    d.add_paragraph("内部资料：星海计划 联系人电话 13800138000 邮箱 lin.xiaolan@example.test")
    d.save(src_docx)
    w = Workbook()
    s = w.active
    s["A1"], s["B1"], s["A2"], s["B2"] = "合作单位", "晨星科技", "手机号", "13800138000"
    w.save(src_xlsx)
    pythoncom.CoInitialize()
    word = None
    excel = None
    wd = wb = None
    try:
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        word.AutomationSecurity = 3
        wd = word.Documents.Open(str(src_docx.resolve()), ReadOnly=True, AddToRecentFiles=False)
        wd.SaveAs2(str((root / "source.doc").resolve()), FileFormat=0)
        wd.Close(False)
        wd = None
        excel = win32com.client.DispatchEx("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        excel.AskToUpdateLinks = False
        excel.EnableEvents = False
        excel.AutomationSecurity = 3
        wb = excel.Workbooks.Open(str(src_xlsx.resolve()), UpdateLinks=0, ReadOnly=True)
        wb.SaveAs(str((root / "source.xls").resolve()), FileFormat=56)
        wb.Close(False)
        wb = None
    finally:
        for obj in (wd, wb):
            if obj is not None:
                try:
                    obj.Close(False)
                except Exception:
                    pass
        for app in (word, excel):
            if app is not None:
                try:
                    app.Quit()
                except Exception:
                    pass
        word = excel = None
        import gc
        gc.collect()
    return root / "source.doc", root / "source.xls"


def test_legacy_doc_xls_convert_and_export(tmp_path: Path):
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    doc_path, xls_path = _make_legacy_fixtures(fixtures)
    token = "pytest-legacy-token"
    with TestClient(create_app(tmp_path / "runtime", session_token=token)) as client:
        assert client.post("/api/session", headers={"x-session-token": token}).status_code == 200
        created = client.post("/api/projects", json={"name": "旧格式验收（虚构）", "keywords": ["星海计划", "晨星科技"]})
        assert created.status_code == 201
        pid = created.json()["id"]
        record_ids = []
        for path, modern in ((doc_path, "docx"), (xls_path, "xlsx")):
            before = path.read_bytes()
            with path.open("rb") as handle:
                uploaded = client.post(f"/api/projects/{pid}/records", files={"file": (path.name, handle)})
            assert uploaded.status_code == 201, uploaded.text
            data = uploaded.json()
            assert data["format"] == modern and data["name"].endswith("." + modern)
            assert "旧格式" in data["warnings"][0]
            assert path.read_bytes() == before  # 原始上传件不被改写
            record_ids.append(data["recordId"])
        detail = client.get(f"/api/projects/{pid}/records/{record_ids[0]}").json()
        assert {"星海计划", "13800138000", "lin.xiaolan@example.test"} <= {h["value"] for h in detail["hits"]}
        detail2 = client.get(f"/api/projects/{pid}/records/{record_ids[1]}").json()
        assert {"晨星科技", "13800138000"} <= {h["value"] for h in detail2["hits"]}
        exported = client.post(f"/api/projects/{pid}/exports")
        assert exported.status_code == 201, exported.text
        assert {f["format"] for f in exported.json()["files"]} == {"docx", "xlsx"}
        assert all("旧格式" in warning for warning in exported.json()["warnings"])
