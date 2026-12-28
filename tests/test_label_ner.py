from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from offline_mask.domain.policy import detect_text
from offline_mask.web.app import create_app


def _client(tmp_path: Path) -> TestClient:
    token = "pytest-label-ner-local-token"
    c = TestClient(create_app(data_dir=tmp_path / "data", static_dir=tmp_path / "static", session_token=token))
    assert c.post("/api/session", headers={"x-session-token": token}).status_code == 200
    return c


def test_labeled_entities_are_opt_in_conservative_and_whitelist_aware():
    text = (
        "联系人：林晓岚（虚构姓名）；合作单位：晨星科技有限公司；"
        "联系地址：北京市朝阳区星河路88号；手机：13800138000。\n"
        "姓名：李明负责本次项目。单位：待定。地址：见附件。\n"
        "负责人：周明远。白名单示例 负责人：保留甲。\n"
    )
    # 未启用扩展规则时，不因升级而改变 P0 的自动命中。
    assert {c.label for c in detect_text(text, "u1", "")} == {"phone"}
    rules = {
        "extended": True,
        "custom": [],
        "whitelist": [{"kind": "literal", "pattern": "保留甲"}],
    }
    hits = detect_text(text, "u1", "", rules)
    values = {(h.label, text[h.start:h.end]) for h in hits}
    assert ("person_name", "林晓岚") in values
    assert ("person_name", "周明远") in values
    assert ("organization", "晨星科技有限公司") in values
    assert ("address", "北京市朝阳区星河路88号") in values
    assert ("phone", "13800138000") in values
    # 自由句、占位词、无结构地址与白名单都不应变成实体。
    joined = {v for _, v in values}
    assert not ({"李明负责本次项目", "待定", "见附件", "保留甲"} & joined)


def test_labeled_entities_mask_export_and_restore_through_api(tmp_path: Path):
    with _client(tmp_path) as c:
        pid = c.post("/api/projects", json={"name": "标签弱识别验收"}).json()["id"]
        source = "法定代表人：陈一鸣；合作单位：远帆测试有限公司；地址：上海市浦东新区示例路66号。"
        rec = c.post(
            f"/api/projects/{pid}/records",
            files={"file": ("台账.txt", source.encode("utf-8"), "text/plain")},
        )
        assert rec.status_code == 201, rec.text
        rid = rec.json()["recordId"]
        before = c.get(f"/api/projects/{pid}/records/{rid}").json()
        assert not any(h["label"] in {"person_name", "organization", "address"} for h in before["hits"])

        saved = c.put(f"/api/projects/{pid}/rules", json={"extended": True, "custom": [], "whitelist": []})
        assert saved.status_code == 200, saved.text
        detail = c.get(f"/api/projects/{pid}/records/{rid}").json()
        by_value = {h["value"]: h for h in detail["hits"]}
        assert {"陈一鸣", "远帆测试有限公司", "上海市浦东新区示例路66号"} <= set(by_value)
        assert {by_value[v]["label"] for v in ("陈一鸣", "远帆测试有限公司", "上海市浦东新区示例路66号")} == {
            "person_name", "organization", "address",
        }
        # 人工可取消弱候选，取消后不得进入导出。
        rejected = by_value["陈一鸣"]
        assert c.patch(
            f"/api/projects/{pid}/hits/{rejected['id']}", json={"accepted": False}
        ).status_code == 200

        exported = c.post(f"/api/projects/{pid}/exports")
        assert exported.status_code == 201, exported.text
        payload = exported.json()
        eid = payload["exportId"]
        mapping = c.get(f"/api/projects/{pid}/exports/{eid}/mapping").json()
        labels = {e["label"] for e in mapping["entities"]}
        assert {"organization", "address"} <= labels
        assert "person_name" not in labels
        raw_map = str(mapping)
        assert "远帆测试有限公司" not in raw_map and "上海市浦东新区示例路66号" not in raw_map

        download = c.get(f"/api/projects/{pid}/exports/{eid}/files/{rid}")
        assert download.status_code == 200
        redacted = download.content.decode("utf-8")
        assert "远帆测试有限公司" not in redacted
        assert "上海市浦东新区示例路66号" not in redacted
        assert "陈一鸣" in redacted  # 明确取消的弱候选保留
        aliases = {e["label"]: e["mainAlias"] for e in mapping["entities"]}
        restored = c.post(
            f"/api/projects/{pid}/restore",
            json={"exportId": eid, "text": f"AI 返回：合作单位 {aliases['organization']}，地址 {aliases['address']}。"},
        )
        assert restored.status_code == 200, restored.text
        assert "远帆测试有限公司" in restored.json()["text"]
        assert "上海市浦东新区示例路66号" in restored.json()["text"]


def test_labeled_job_and_relationship_candidates_are_opt_in_and_filtered():
    text = (
        "职位：财务总监；职务：待定；岗位：负责整理合同。\n"
        "与甲方关系：配偶；社会关系：无；亲属关系：详见附件；关系：同事。\n"
        "白名单：职位：外部董事。"
    )
    # 默认 P0 不因新增弱识别而改变。
    assert detect_text(text, "u1", "") == []
    rules = {"extended": True, "custom": [], "whitelist": [{"kind": "literal", "pattern": "外部董事"}]}
    hits = detect_text(text, "u1", "", rules)
    values = {(hit.label, text[hit.start:hit.end]) for hit in hits}
    assert ("job_title", "财务总监") in values
    assert ("relationship", "配偶") in values
    assert ("relationship", "同事") in values
    joined = {value for _, value in values}
    assert not ({"待定", "负责整理合同", "无", "详见附件", "外部董事"} & joined)


def test_labeled_job_title_exports_alias_and_restores(tmp_path: Path):
    with _client(tmp_path) as c:
        pid = c.post("/api/projects", json={"name": "职位关系验收（虚构）"}).json()["id"]
        rec = c.post(
            f"/api/projects/{pid}/records",
            files={"file": ("任职说明.txt", "职位：财务总监；与甲方关系：配偶。".encode("utf-8"), "text/plain")},
        )
        assert rec.status_code == 201, rec.text
        rid = rec.json()["recordId"]
        assert c.get(f"/api/projects/{pid}/records/{rid}").json()["hits"] == []
        assert c.put(f"/api/projects/{pid}/rules", json={"extended": True, "custom": [], "whitelist": []}).status_code == 200
        detail = c.get(f"/api/projects/{pid}/records/{rid}").json()
        labels = {hit["value"]: hit["label"] for hit in detail["hits"]}
        assert labels["财务总监"] == "job_title"
        assert labels["配偶"] == "relationship"
        exported = c.post(f"/api/projects/{pid}/exports")
        assert exported.status_code == 201, exported.text
        info = exported.json()
        download = c.get(f"/api/projects/{pid}/exports/{info['exportId']}/files/{rid}")
        redacted = download.content.decode("utf-8")
        assert "财务总监" not in redacted and "配偶" not in redacted
        mapping = c.get(f"/api/projects/{pid}/exports/{info['exportId']}/mapping").json()
        aliases = {entity["label"]: entity["mainAlias"] for entity in mapping["entities"]}
        assert {"job_title", "relationship"} <= set(aliases)
        restored = c.post(
            f"/api/projects/{pid}/restore",
            json={"exportId": info["exportId"], "text": f"AI 回复：{aliases['job_title']} / {aliases['relationship']}"},
        )
        assert restored.status_code == 200, restored.text
        assert restored.json()["text"] == "AI 回复：财务总监 / 配偶"
