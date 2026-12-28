from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from offline_mask.detectors.stat_ner import detect_statistical_entities, load_model
from offline_mask.domain.policy import detect_text
from offline_mask.web.app import create_app


def _client(tmp_path: Path) -> TestClient:
    token = "pytest-local-stat-ner-token"
    client = TestClient(create_app(data_dir=tmp_path / "data", static_dir=tmp_path / "static", session_token=token))
    assert client.post("/api/session", headers={"x-session-token": token}).status_code == 200
    return client


def test_bundled_statistical_model_is_offline_documented_and_opt_in():
    model_path = Path(__file__).parents[1] / "src" / "offline_mask" / "detectors" / "stat_ner_model.json"
    raw = json.loads(model_path.read_text(encoding="utf-8"))
    assert raw["format"] == "offline-stat-ner-v1"
    assert raw["metadata"]["training_seed"] == 20261224
    assert "synthetic" in raw["metadata"]["training_scope"]
    metrics = raw["metadata"]["heldout_synthetic_metrics"]
    # 回归门槛低于当前实测值，防止意外退化；不将这些合成指标当作真实业务准确率。
    assert metrics["per"]["f1"] >= 0.90
    assert metrics["org"]["precision"] >= 0.90
    loaded = load_model()
    assert loaded.metadata["training_seed"] == 20261224

    sentence = "负责人林晓岚已确认，请周明远审批；合作方为上海云栖信息科技有限公司。"
    default_hits = detect_text(sentence, "u1", "")
    assert not any(hit.label in {"person_name", "organization"} for hit in default_hits)
    enabled = detect_text(sentence, "u1", "", {"extended": False, "stat_ner": True, "custom": [], "whitelist": []})
    pairs = {(hit.label, sentence[hit.start:hit.end]) for hit in enabled}
    assert pairs == {
        ("person_name", "林晓岚"),
        ("person_name", "周明远"),
        ("organization", "上海云栖信息科技有限公司"),
    }


def test_local_ner_common_names_compound_names_and_organization_guards():
    sentence = (
        "欧阳明远代表公司签约。请审核南帆大学的申请。"
        "员工王小明负责归档，联系人张三，请李四确认。"
        "供应商远山新材料有限公司已交付；乙方为北京星河科技有限公司与上海星河科技有限公司。"
    )
    hits = detect_statistical_entities(sentence, "u1")
    pairs = {(hit.label, sentence[hit.start:hit.end]) for hit in hits}
    assert ("person_name", "欧阳明远") in pairs
    assert {("person_name", name) for name in ("王小明", "张三", "李四")} <= pairs
    assert ("organization", "南帆大学") in pairs
    assert ("organization", "远山新材料有限公司") in pairs
    assert ("organization", "北京星河科技有限公司") in pairs
    assert ("organization", "上海星河科技有限公司") in pairs
    # 不得把“代表公司”当机构，也不得把“南帆大”切片当姓名。
    assert not any(label == "organization" and "代表公司" in value for label, value in pairs)
    assert not any(label == "person_name" and value == "南帆大" for label, value in pairs)
    assert not any(value.startswith(("供应商", "为", "系")) for _, value in pairs)


def test_ner_plugin_obeys_whitelist_and_can_be_disabled_without_mutating_p0(tmp_path: Path):
    with _client(tmp_path) as client:
        pid = client.post("/api/projects", json={"name": "本地统计 NER 验收（虚构）"}).json()["id"]
        text = "会议纪要：负责人林晓岚确认由周明远负责；合作方为上海云栖信息科技有限公司。保留示例：林晓岚。"
        rec = client.post(
            f"/api/projects/{pid}/records",
            files={"file": ("会议纪要.txt", text.encode("utf-8"), "text/plain")},
        )
        assert rec.status_code == 201, rec.text
        rid = rec.json()["recordId"]
        before = client.get(f"/api/projects/{pid}/records/{rid}").json()
        assert not any(h["label"] in {"person_name", "organization"} for h in before["hits"])

        rejected = client.put(f"/api/projects/{pid}/rules", json={"extended": False, "stat_ner": ["invalid"]})
        assert rejected.status_code == 422
        saved = client.put(
            f"/api/projects/{pid}/rules",
            json={
                "extended": False,
                "stat_ner": True,
                "custom": [],
                "whitelist": [{"kind": "literal", "pattern": "林晓岚"}],
            },
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["rules"]["stat_ner"] is True
        detail = client.get(f"/api/projects/{pid}/records/{rid}").json()
        labels_by_value = {(h["label"], h["value"]) for h in detail["hits"]}
        assert ("person_name", "林晓岚") not in labels_by_value  # 白名单优先于可选模型
        assert ("person_name", "周明远") in labels_by_value
        assert ("organization", "上海云栖信息科技有限公司") in labels_by_value

        exported = client.post(f"/api/projects/{pid}/exports")
        assert exported.status_code == 201, exported.text
        export_id = exported.json()["exportId"]
        download = client.get(f"/api/projects/{pid}/exports/{export_id}/files/{rid}")
        assert download.status_code == 200
        redacted = download.content.decode("utf-8")
        assert "周明远" not in redacted and "上海云栖信息科技有限公司" not in redacted
        assert "林晓岚" in redacted  # 白名单保留，不能偷偷脱敏
        restored = client.post(
            f"/api/projects/{pid}/restore",
            json={"exportId": export_id, "text": redacted},
        )
        assert restored.status_code == 200, restored.text
        assert restored.json()["text"] == text
