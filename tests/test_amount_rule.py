from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from offline_mask.detectors.validators_zh import amount_valid
from offline_mask.domain.contracts import CURRENT_DETECTION_REVISION
from offline_mask.domain.policy import detect_text
from offline_mask.domain.ruleset import normalize_rules
from offline_mask.vault.store import VaultStore
from offline_mask.web.app import create_app


def test_amounts_are_default_on_and_cover_currency_forms():
    text = (
        "合同金额人民币1,234.56万元；另付人民币 100 万元整，冲回 -1,234.50万元，"
        "保证金100万元；外币 USD 12,345.67、$1,200、港币￥2,000元；"
        "预算3.5亿元、备用金5千元、经费2千万。"
    )
    hits = detect_text(text, "u1", [], normalize_rules({}))
    assert [hit.label for hit in hits] == ["amount"] * 10
    assert {hit.rule_id for hit in hits} == {"builtin:amount"}
    assert {hit.display_label for hit in hits} == {"金额"}
    assert [(hit.start, hit.end) for hit in hits] == sorted((hit.start, hit.end) for hit in hits)
    for hit in hits:
        assert amount_valid(text[hit.start : hit.end])

    disabled = normalize_rules({"disabled_builtin": ["builtin:amount"]})
    assert detect_text("合同金额100万元，预算3.5亿元。", "u1", [], disabled) == []
    white = normalize_rules({"whitelist": [{"kind": "literal", "pattern": "100万元"}]})
    probe = "合同金额100万元，预算3.5亿元。"
    assert [probe[h.start:h.end] for h in detect_text(probe, "u1", [], white)] == ["3.5亿元"]


def test_amount_rule_does_not_treat_dates_counts_or_malformed_numbers_as_money():
    text = "2024年，PRJ-2026，编号1001，数量12个，比例3.5%，版本v12.34，100元素，12,34万元，12.34.56元。"
    assert detect_text(text, "u1", [], normalize_rules({})) == []
    for value in ("100万元", "人民币100元", "USD 12,345.67", "$1,200", "-1,234.50万元", "5千元", "2千万"):
        assert amount_valid(value), value
    for value in ("100", "2024年", "12个", "3.5%", "100元素", "12,34万元", "12.34.56元", "整"):
        assert not amount_valid(value), value


def test_amount_export_replaces_values_and_restores(tmp_path: Path):
    token = "pytest-local-amount-token"
    text = "会议记录：合同金额100万元，另付人民币1,234.56万元，供应商结算账号另行核对。"
    with TestClient(create_app(data_dir=tmp_path / "data", static_dir=tmp_path / "static", session_token=token)) as client:
        assert client.post("/api/session", headers={"x-session-token": token}).status_code == 200
        pid = client.post("/api/projects", json={"name": "金额脱敏验收（虚构）"}).json()["id"]
        rec = client.post(
            f"/api/projects/{pid}/records",
            files={"file": ("会议记录.txt", text.encode("utf-8"), "text/plain")},
        )
        assert rec.status_code == 201, rec.text
        rid = rec.json()["recordId"]
        detail = client.get(f"/api/projects/{pid}/records/{rid}").json()
        amount_hits = [h for h in detail["hits"] if h["label"] == "amount"]
        assert {h["value"] for h in amount_hits} == {"100万元", "人民币1,234.56万元"}
        exported = client.post(f"/api/projects/{pid}/exports")
        assert exported.status_code == 201, exported.text
        export_id = exported.json()["exportId"]
        download = client.get(f"/api/projects/{pid}/exports/{export_id}/files/{rid}")
        assert download.status_code == 200
        redacted = download.content.decode("utf-8")
        assert "100万元" not in redacted and "1,234.56万元" not in redacted
        assert "〈金额1〉" in redacted and "〈金额2〉" in redacted
        restored = client.post(f"/api/projects/{pid}/restore", json={"exportId": export_id, "text": redacted})
        assert restored.status_code == 200, restored.text
        assert restored.json()["text"] == text


def test_legacy_vault_is_rescanned_once_and_review_state_is_preserved(tmp_path: Path):
    data = tmp_path / "data"
    source = tmp_path / "finance.txt"
    source.write_text("联系人电话13800138000，合同金额100万元，另付人民币1,234.56万元。", encoding="utf-8")
    store = VaultStore(data)
    project = store.create_project("旧项目升级验收（虚构）")
    # 模拟旧版本：没有金额规则，因此最初只产生手机号命中。
    store.set_rules(project.id, normalize_rules({"disabled_builtin": ["builtin:amount"]}))
    record_id = store.add_record(project.id, temp_path=source, original_name="finance.txt", fmt="txt")["recordId"]
    record = store.get(project.id).records[record_id]
    phone = next(hit for hit in record.hits.values() if hit.label == "phone")
    assert all(hit.label != "amount" for hit in record.hits.values())
    store.set_hit_status(project.id, phone.id, False)
    # 去掉旧版不可能存在的禁用项与修订号，还原成旧版密文元数据。
    project.rules["disabled_builtin"] = []
    project.detection_revision = 0
    old_revision = project.revision
    store.persistence.save_project(project)
    store.close()

    reopened = VaultStore(data)
    upgraded = reopened.get(project.id)
    assert upgraded.detection_revision == CURRENT_DETECTION_REVISION
    assert upgraded.revision == old_revision + 1
    hits = upgraded.records[record_id].hits.values()
    assert {hit.label for hit in hits} == {"phone", "amount"}
    assert {hit.value for hit in hits if hit.label == "amount"} == {"100万元", "人民币1,234.56万元"}
    assert next(hit for hit in hits if hit.label == "phone").status == "rejected"
    assert sum(1 for item in reopened.audit_tail() if item.get("action") == "project.detection_upgraded") == 1
    reopened.close()

    again = VaultStore(data)
    assert again.get(project.id).revision == old_revision + 1
    assert sum(1 for item in again.audit_tail() if item.get("action") == "project.detection_upgraded") == 1
    again.close()
