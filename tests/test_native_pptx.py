from __future__ import annotations

from pathlib import Path
import zipfile

from fastapi.testclient import TestClient

from offline_mask.engines import EngineError
from offline_mask.engines.base import RedactionEdit
from offline_mask.engines.pptx import PptxEngine
from offline_mask.web.app import create_app


FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_presentation.pptx"
TOKEN = "pptx-offline-session"


def _plan(units, replacements):
    result = {}
    for unit in units:
        edits = []
        for original, alias in replacements:
            start = unit.text.find(original)
            if start >= 0:
                edits.append(RedactionEdit(start, start + len(original), alias))
        result[unit.id] = edits
    return result


def test_native_pptx_editable_redaction_and_carrier_removal(tmp_path: Path):
    engine = PptxEngine()
    source = tmp_path / "synthetic.pptx"
    # Add unreferenced comment/media residue to ensure packaging uses a strict whitelist.
    with zipfile.ZipFile(FIXTURE) as original, zipfile.ZipFile(source, "w") as mutated:
        for item in original.infolist():
            mutated.writestr(item, original.read(item.filename))
        mutated.writestr("ppt/comments/comment1.xml", "<comments><text>林晓岚秘密备注</text></comments>")
        mutated.writestr("ppt/media/logo.png", b"not-a-real-image-but-private-residue")
        mutated.writestr("ppt/embeddings/embedded.bin", b"private-attachment")

    extracted = engine.extract(source)
    assert extracted.format == "pptx" and extracted.coverage["nativeFormat"] is True
    assert [unit.text for unit in extracted.units] == [
        "内部资料：星海计划（虚构演示样本）",
        "联系人：林晓岚",
        "手机号：13800138000",
        "邮箱：lin.xiaolan@example.test",
        "合作单位：晨星科技",
    ]
    warnings = "\n".join(extracted.warnings)
    assert "演讲者备注" in warnings and "批注" in warnings
    assert "图片" in warnings and "嵌入对象" in warnings

    output = tmp_path / "redacted.pptx"
    engine.render(
        source, output,
        edits_by_unit=_plan(extracted.units, [
            ("星海计划", "〈项目甲〉"), ("林晓岚", "〈联系人甲〉"),
            ("13800138000", "〈电话甲〉"), ("lin.xiaolan@example.test", "〈邮箱甲〉"),
            ("晨星科技", "〈合作方甲〉"),
        ]),
    )
    redacted = engine.extract(output)
    assert [unit.text for unit in redacted.units] == [
        "内部资料：〈项目甲〉（虚构演示样本）",
        "联系人：〈联系人甲〉",
        "手机号：〈电话甲〉",
        "邮箱：〈邮箱甲〉",
        "合作单位：〈合作方甲〉",
    ]
    assert redacted.warnings == []
    # Native, editable DrawingML text remains; notes/comments/media/embeddings are physically gone.
    with zipfile.ZipFile(output) as archive:
        names = set(archive.namelist())
        assert "ppt/presentation.xml" in names and "ppt/slides/slide1.xml" in names
        assert "ppt/slideMasters/slideMaster1.xml" in names and "ppt/theme/theme1.xml" in names
        assert not any(token in name.lower() for name in names for token in (
            "notesslides", "notesmasters", "comments", "media/", "embeddings/", "vbaproject", "external",
        ))
        package_text = b"\n".join(
            archive.read(name) for name in names if name.endswith((".xml", ".rels"))
        ).decode("utf-8")
        for secret in ("星海计划", "林晓岚", "13800138000", "lin.xiaolan@example.test", "晨星科技"):
            assert secret not in package_text
        assert "TargetMode=\"External\"" not in package_text
        assert "〈项目甲〉" in archive.read("ppt/slides/slide1.xml").decode("utf-8")
    expected = {unit.id: unit.text for unit in redacted.units}
    engine.verify(source, output, originals=[], expected_units=expected)

    # Tampering after export must fail the independent zero-residue scan.
    tampered = tmp_path / "tampered.pptx"
    with zipfile.ZipFile(output) as original, zipfile.ZipFile(tampered, "w") as copy:
        for item in original.infolist():
            data = original.read(item.filename)
            if item.filename == "ppt/slides/slide1.xml":
                data = data.replace("〈项目甲〉".encode(), "星海计划".encode())
            copy.writestr(item, data)
    try:
        engine.verify(source, tampered, originals=["星海计划"], expected_units=expected)
    except EngineError:
        pass
    else:
        raise AssertionError("tampered PPTX passed verification")


def test_native_pptx_partial_rejection_preserves_only_unmarked_occurrence(tmp_path: Path):
    engine = PptxEngine()
    extracted = engine.extract(FIXTURE)
    plan = _plan(extracted.units, [("星海计划", "〈关键词1〉")])
    output = tmp_path / "partial.pptx"
    engine.render(FIXTURE, output, edits_by_unit=plan)
    actual = {unit.id: unit.text for unit in engine.extract(output).units}
    assert "联系人：林晓岚" in actual.values()
    assert "手机号：13800138000" in actual.values()
    assert actual["u000001"] == "内部资料：〈关键词1〉（虚构演示样本）"
    engine.verify(
        FIXTURE, output, originals=["星海计划", "林晓岚"],
        expected_units=actual, allowed_originals={"林晓岚": 1},
    )


def test_native_pptx_api_export_mapping_and_restore(tmp_path: Path):
    app = create_app(tmp_path / "data", session_token=TOKEN)
    with TestClient(app) as client:
        assert client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
        created = client.post("/api/projects", json={"name": "原生演示文稿验收（虚构）", "keywords": ["星海计划", "晨星科技"]})
        assert created.status_code == 201
        project_id = created.json()["id"]
        with FIXTURE.open("rb") as handle:
            upload = client.post(
                f"/api/projects/{project_id}/records",
                files={"file": ("内部资料_虚构.pptx", handle)},
                data={"relativePath": "演示资料/内部资料_虚构.pptx"},
            )
        assert upload.status_code == 201, upload.text
        payload = upload.json()
        assert payload["duplicate"] is False and payload["format"] == "pptx"
        assert any("演讲者备注" in warning for warning in payload["warnings"])
        project = client.get(f"/api/projects/{project_id}").json()
        assert project["stats"]["hits"] == 4
        record = project["records"][0]
        assert record["format"] == "pptx"
        assert record["warnings"] and any("演讲者备注" in warning for warning in record["warnings"])

        exported = client.post(f"/api/projects/{project_id}/exports")
        assert exported.status_code == 201, exported.text
        info = exported.json()
        assert info["project"]["stats"]["accepted"] == 4
        export_id = info["exportId"]
        entry = info["files"][0]
        assert Path(entry["relativePath"]).suffix == ".pptx"
        download = client.get(f"/api/projects/{project_id}/exports/{export_id}/files/{entry['recordId']}")
        assert download.status_code == 200
        saved = tmp_path / "server-download.pptx"
        saved.write_bytes(download.content)
        final_units = {unit.id: unit.text for unit in PptxEngine().extract(saved).units}
        assert final_units["u000001"].startswith("内部资料：〈")
        assert final_units["u000003"].startswith("手机号：〈手机号")
        assert final_units["u000004"].startswith("邮箱：〈邮箱")
        assert final_units["u000005"].startswith("合作单位：〈")
        mapping = client.get(f"/api/projects/{project_id}/exports/{export_id}/mapping")
        assert mapping.status_code == 200
        mapping_text = mapping.text
        for secret in ("13800138000", "lin.xiaolan@example.test", "星海计划", "晨星科技"):
            assert secret not in mapping_text
        aliases = {unit.text.split("：", 1)[1] for unit in PptxEngine().extract(saved).units if unit.id != "u000002"}
        restored = client.post(
            f"/api/projects/{project_id}/restore",
            json={"exportId": export_id, "text": "内部回复：" + "；".join(sorted(aliases)) + "。未匹配 〈不存在9〉。"},
        )
        assert restored.status_code == 200, restored.text
        value = restored.json()["text"]
        for secret in ("13800138000", "lin.xiaolan@example.test", "星海计划", "晨星科技"):
            assert secret in value
        assert "〈不存在9〉" in value

        # File-level restore accepts the actual redacted PPTX download and rebuilds editable text.
        with saved.open("rb") as handle:
            restored_file = client.post(
                f"/api/projects/{project_id}/restore-file",
                data={"recordId": entry["recordId"], "exportId": export_id},
                files={"file": ("内部资料_虚构.pptx", handle, "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
            )
        assert restored_file.status_code == 200, restored_file.text
        assert restored_file.headers["content-type"].startswith(
            "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        )
        assert int(restored_file.headers["x-restore-replaced"]) == 4
        assert int(restored_file.headers["x-restore-used-aliases"]) == 4
        restored_path = tmp_path / "restored-editable.pptx"
        restored_path.write_bytes(restored_file.content)
        restored_units = PptxEngine().extract(restored_path).units
        assert [unit.kind for unit in restored_units] == ["slideParagraph"] * 5
        assert [unit.text for unit in restored_units] == [
            unit.text for unit in PptxEngine().extract(FIXTURE).units
        ]
        with zipfile.ZipFile(restored_path) as archive:
            assert "ppt/slides/slide1.xml" in archive.namelist()
            assert not any("media/" in name or "notesSlides/" in name for name in archive.namelist())
