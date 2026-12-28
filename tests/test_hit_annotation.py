from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from offline_mask.web.app import create_app


TOKEN = "pytest-annotation-session"


def _login(client: TestClient) -> None:
    response = client.post("/api/session", headers={"x-session-token": TOKEN})
    assert response.status_code == 200


def test_hit_note_is_encrypted_persistent_and_excluded_from_export_and_audit(tmp_path: Path):
    data_dir = tmp_path / "local-data"
    data_dir.mkdir()
    app = create_app(data_dir, session_token=TOKEN)
    with TestClient(app) as client:
        _login(client)
        created = client.post(
            "/api/projects",
            json={"name": "审阅批注离线自检（虚构）", "keywords": []},
        )
        assert created.status_code == 201
        project_id = created.json()["id"]
        uploaded = client.post(
            f"/api/projects/{project_id}/records",
            files={
                "file": (
                    "虚构回访记录.txt",
                    "对外回访：13800138000，邮箱 lin.xiaolan@example.test。\n".encode("utf-8"),
                    "text/plain",
                )
            },
            data={"relativePath": "回访材料/虚构回访记录.txt"},
        )
        assert uploaded.status_code == 201, uploaded.text
        record_id = uploaded.json()["recordId"]
        detail = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
        phone = next(hit for hit in detail["hits"] if hit["value"] == "13800138000")
        email = next(hit for hit in detail["hits"] if hit["value"] == "lin.xiaolan@example.test")
        assert phone["note"] == ""
        assert email["note"] == ""

        # 批注故意引用原文，用来验证它不会进入导出、映射、审计明文或本机磁盘明文。
        note = "财务已复核原文 13800138000：仅对本次对外副本脱敏。"
        before_revision = app.state.store.get(project_id).revision
        saved = client.patch(
            f"/api/projects/{project_id}/hits/{phone['id']}/note",
            json={"note": f"  {note}  "},
        )
        assert saved.status_code == 200, saved.text
        saved_hit = next(hit for hit in saved.json()["hits"] if hit["id"] == phone["id"])
        other_hit = next(hit for hit in saved.json()["hits"] if hit["id"] == email["id"])
        assert saved_hit["note"] == note
        assert other_hit["note"] == ""
        assert saved_hit["accepted"] is True and saved_hit["alias"] == phone["alias"]
        assert app.state.store.get(project_id).revision == before_revision + 1

        # 重复保存相同内容不应产生修订或额外审计动作。
        again = client.patch(
            f"/api/projects/{project_id}/hits/{phone['id']}/note", json={"note": note}
        )
        assert again.status_code == 200
        assert app.state.store.get(project_id).revision == before_revision + 1

        # 长度、控制字符与未知命中均在服务端拒绝，已有批注不被破坏。
        too_long = client.patch(
            f"/api/projects/{project_id}/hits/{phone['id']}/note", json={"note": "长" * 301}
        )
        assert too_long.status_code == 422
        assert too_long.json()["error"]["code"] == "NOTE_TOO_LONG"
        invalid = client.patch(
            f"/api/projects/{project_id}/hits/{phone['id']}/note", json={"note": "abc\u0001def"}
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "INVALID_NOTE"
        missing = client.patch(
            f"/api/projects/{project_id}/hits/hit_does_not_exist/note", json={"note": "x"}
        )
        assert missing.status_code == 404

        # 取消识别后自动命中仍作为 rejected 项保留，批注也保留供复核。
        rejected = client.patch(
            f"/api/projects/{project_id}/hits/{phone['id']}", json={"accepted": False}
        )
        assert rejected.status_code == 200
        after_reject = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
        retained = next(hit for hit in after_reject["hits"] if hit["id"] == phone["id"])
        assert retained["accepted"] is False and retained["note"] == note

        # 审计只记录动作/是否非空，不记录批注内容。
        tail = app.state.store.audit_tail(200)
        annotated = [event for event in tail if event.get("action") == "hit.annotated"]
        assert annotated and annotated[-1]["hasNote"] is True
        assert note not in json.dumps(tail, ensure_ascii=False)

        # 批注可以清空，清空后仍保持 API 可读。
        cleared = client.patch(
            f"/api/projects/{project_id}/hits/{phone['id']}/note", json={"note": "   "}
        )
        assert cleared.status_code == 200
        assert next(hit for hit in cleared.json()["hits"] if hit["id"] == phone["id"])["note"] == ""
        assert client.patch(
            f"/api/projects/{project_id}/hits/{phone['id']}/note", json={"note": note}
        ).status_code == 200

    # 关闭应用后用新的实例/会话重新打开同一目录，批注必须仍从密文快照恢复。
    restarted = create_app(data_dir, session_token="pytest-annotation-restart")
    with TestClient(restarted) as client:
        response = client.post(
            "/api/session", headers={"x-session-token": "pytest-annotation-restart"}
        )
        assert response.status_code == 200
        reloaded = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
        restored = next(hit for hit in reloaded["hits"] if hit["id"] == phone["id"])
        assert restored["note"] == note
        assert restored["accepted"] is False

        # 项目明文目录、审计文件、加密信封中都不出现批注名文。
        for path in data_dir.rglob("*"):
            if path.is_file():
                assert note.encode("utf-8") not in path.read_bytes(), path

        # 导出不包含批注；映射仍按选定命中生成，不携带备注；文本副本回执正常。
        exported_response = client.post(f"/api/projects/{project_id}/exports")
        assert exported_response.status_code == 201, exported_response.text
        exported = exported_response.json()
        export_id = exported["exportId"]
        assert note not in json.dumps(exported, ensure_ascii=False)
        mapping = client.get(f"/api/projects/{project_id}/exports/{export_id}/mapping")
        assert mapping.status_code == 200
        assert note.encode("utf-8") not in mapping.content
        assert "13800138000" not in mapping.text
        for entry in exported["files"]:
            download = client.get(
                f"/api/projects/{project_id}/exports/{export_id}/files/{entry['recordId']}"
            )
            assert download.status_code == 200
            assert note.encode("utf-8") not in download.content
        # 导出完成不应清除或改动审阅批注。
        after_export = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
        assert next(hit for hit in after_export["hits"] if hit["id"] == phone["id"])["note"] == note
