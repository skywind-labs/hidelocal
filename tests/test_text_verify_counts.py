from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from offline_mask.engines import EngineError, TextEngine
from offline_mask.web.app import create_app


TOKEN = "pytest-text-verify-token"
PHONE = "13800138000"


def test_text_verify_enforces_exact_retained_counts(tmp_path: Path):
    source_text = f"首处 {PHONE}；次处 {PHONE}。"
    expected_text = f"首处 {PHONE}；次处 〈手机号1〉。"
    source = tmp_path / "source.txt"
    dest = tmp_path / "redacted.txt"
    source.write_bytes(source_text.encode("utf-8"))
    dest.write_bytes(expected_text.encode("utf-8"))
    engine = TextEngine("txt")
    kwargs = {
        "originals": [],
        "expected_units": {"txt:0": expected_text},
    }

    engine.verify(source, dest, allowed_originals={PHONE: 1}, **kwargs)
    engine.verify(source, dest, allowed_originals=None, **kwargs)

    # 期望保留两次但实际只保留一次：说明改写了用户明确取消脱敏的那一处。
    with pytest.raises(EngineError, match="保留的原文数量与审阅决定不一致"):
        engine.verify(source, dest, allowed_originals={PHONE: 2}, **kwargs)
    # 期望保留零次但实际仍有一次：说明已接受的命中残留在副本中。
    with pytest.raises(EngineError, match="保留的原文数量与审阅决定不一致"):
        engine.verify(source, dest, allowed_originals={PHONE: 0}, **kwargs)
    # 期望保留的值在成品中完全不存在，也必须报错，不能被“值不在预期文本中”绕过。
    with pytest.raises(EngineError, match="保留的原文数量与审阅决定不一致"):
        engine.verify(source, dest, allowed_originals={"13900139000": 1}, **kwargs)


@pytest.mark.parametrize(
    ("fmt", "source_text", "expected_text"),
    [
        ("txt", f"保留 {PHONE}；脱敏 {PHONE}。", f"保留 {PHONE}；脱敏 〈手机号1〉。"),
        ("md", f"# 联系\n- 保留 {PHONE}\n- 脱敏 {PHONE}\n", f"# 联系\n- 保留 {PHONE}\n- 脱敏 〈手机号1〉\n"),
        (
            "csv",
            f"角色,联系电话\n保留,{PHONE}\n脱敏,{PHONE}\n",
            f"角色,联系电话\n保留,{PHONE}\n脱敏,〈手机号1〉\n",
        ),
    ],
)
def test_text_engines_verify_partial_retention_for_all_text_formats(
    tmp_path: Path, fmt: str, source_text: str, expected_text: str
):
    source = tmp_path / f"source.{fmt}"
    dest = tmp_path / f"redacted.{fmt}"
    source.write_bytes(source_text.encode("utf-8"))
    dest.write_bytes(expected_text.encode("utf-8"))
    engine = TextEngine(fmt)

    engine.verify(
        source,
        dest,
        originals=[],
        expected_units={f"{fmt}:0": expected_text},
        allowed_originals={PHONE: 1},
    )
    with pytest.raises(EngineError, match="保留的原文数量与审阅决定不一致"):
        engine.verify(
            source,
            dest,
            originals=[],
            expected_units={f"{fmt}:0": expected_text},
            allowed_originals={PHONE: 2},
        )


def test_txt_export_with_one_manually_retained_hit(tmp_path: Path):
    app = create_app(tmp_path / "data", session_token=TOKEN)
    source = tmp_path / "contact.txt"
    source.write_text(f"第一联系人：{PHONE}\n第二联系人：{PHONE}\n", encoding="utf-8")
    with TestClient(app) as client:
        assert client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
        project = client.post("/api/projects", json={"name": "文本局部保留回归-虚构"}).json()
        project_id = project["id"]
        with source.open("rb") as handle:
            uploaded = client.post(
                f"/api/projects/{project_id}/records",
                files={"file": (source.name, handle)},
                data={"relativePath": source.name},
            )
        assert uploaded.status_code == 201, uploaded.text
        record_id = uploaded.json()["recordId"]
        detail = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
        hits = [hit for hit in detail["hits"] if hit["value"] == PHONE]
        assert len(hits) == 2
        rejected = client.patch(
            f"/api/projects/{project_id}/hits/{hits[0]['id']}", json={"accepted": False}
        )
        assert rejected.status_code == 200, rejected.text

        exported_response = client.post(f"/api/projects/{project_id}/exports")
        assert exported_response.status_code == 201, exported_response.text
        exported = exported_response.json()
        assert any("人工保留了 1 处命中未脱敏" in warning for warning in exported["warnings"])
        download = client.get(
            f"/api/projects/{project_id}/exports/{exported['exportId']}/files/{record_id}"
        )
        assert download.status_code == 200, download.text
        output = download.content.decode("utf-8")
        assert output.count(PHONE) == 1
        assert output.count("〈手机号1〉") == 1
        assert f"第一联系人：{PHONE}" in output
        assert "第二联系人：〈手机号1〉" in output
