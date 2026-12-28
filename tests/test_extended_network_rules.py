"""扩展内置实体：URL 与 IPv6 的检测、校验、默认关闭与误报边界。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from offline_mask.domain.policy import detect_text
from offline_mask.domain.rule_dsl import extended_rules
from offline_mask.domain.rules import LABEL_DISPLAY
from offline_mask.web.app import create_app


def _hits(text: str, *, extended: bool = True) -> list[tuple[str, str]]:
    return [
        (hit.label, text[hit.start : hit.end])
        for hit in detect_text(text, "u1", [], {"extended": extended})
    ]


def test_url_and_ipv6_are_explicit_extended_builtins():
    ids = {rule.id: rule for rule in extended_rules()}
    assert {"builtin:url", "builtin:ipv6"} <= ids.keys()
    assert LABEL_DISPLAY["url"] == "网址"
    assert LABEL_DISPLAY["ipv6"] == "IPv6 地址"
    # 旧项目默认不开启扩展规则：原有四类命中不漂移。
    sample = "门户 https://portal.example.test/path 地址 2001:db8::1"
    assert _hits(sample, extended=False) == []


def test_url_detection_keeps_query_and_strips_sentence_punctuation():
    text = (
        "门户 https://portal.example.test/a?email=lin.xiaolan%40example.test&id=42。"
        "备用 www.example.test. 以及 ftp://files.example.test/pub/report.txt；"
    )
    assert _hits(text) == [
        ("url", "https://portal.example.test/a?email=lin.xiaolan%40example.test&id=42"),
        ("url", "www.example.test"),
        ("url", "ftp://files.example.test/pub/report.txt"),
    ]


def test_ipv6_detection_validates_compressed_and_scoped_forms_without_mac_or_time_false_positives():
    text = (
        "主站 2001:db8::1，管理口 fe80::1%eth0，本机 ::1。"
        "MAC AA:BB:CC:DD:EE:FF，时间 12:30:45，版本号 1:2:3:4:5:6:7:8:9。"
    )
    assert _hits(text) == [
        ("ipv6", "2001:db8::1"),
        ("ipv6", "fe80::1%eth0"),
        ("ipv6", "::1"),
        ("mac", "AA:BB:CC:DD:EE:FF"),
    ]


def test_ipv6_accepts_ipv4_embedded_forms_and_strips_ascii_sentence_period():
    text = (
        "映射地址 ::ffff:192.0.2.128. "
        "文档前缀 2001:db8::192.0.2.33; "
        "英文句末 host 2001:db8::1.Next. "
        "非法尾部 2001:db8::1.999 不得被误当为合法 IPv6。"
    )
    assert _hits(text) == [
        ("ipv6", "::ffff:192.0.2.128"),
        ("ipv6", "2001:db8::192.0.2.33"),
        ("ipv6", "2001:db8::1"),
    ]


def test_invalid_urls_are_not_recognized():
    # 无点主机、双点主机和空主机在验证器中拒绝；普通邮箱仍按原规则识别。
    text = "错误 www..example.test 和 http:// 以及 https://-bad.example.test；正常 lin.xiaolan@example.test"
    hits = _hits(text)
    assert hits == [("email", "lin.xiaolan@example.test")]


def test_url_containing_email_or_ipv6_is_redacted_as_one_url_without_fragment_hits():
    text = "登录 https://portal.example.test/reset?mail=lin.xiaolan@example.test 与 http://[2001:db8::8]/admin"
    hits = _hits(text)
    assert hits == [
        ("url", "https://portal.example.test/reset?mail=lin.xiaolan@example.test"),
        ("url", "http://[2001:db8::8]/admin"),
    ]


def test_network_entities_export_mapping_and_restore_end_to_end(tmp_path: Path):
    token = "pytest-network-rules-session"
    app = create_app(tmp_path, session_token=token)
    with TestClient(app) as client:
        assert client.post("/api/session", headers={"x-session-token": token}).status_code == 200
        project = client.post("/api/projects", json={"name": "网络实体自检（虚构）", "keywords": []})
        assert project.status_code == 201
        project_id = project.json()["id"]
        rules = client.put(
            f"/api/projects/{project_id}/rules",
            json={"extended": True, "custom": [], "whitelist": []},
        )
        assert rules.status_code == 200, rules.text
        url = "https://portal.example.test/reset?mail=lin.xiaolan@example.test"
        ipv6 = "2001:db8::1"
        source = f"门户入口：{url}\n测试服务器：{ipv6}\n".encode("utf-8")
        uploaded = client.post(
            f"/api/projects/{project_id}/records",
            files={"file": ("虚构网络清单.txt", source, "text/plain")},
            data={"relativePath": "网络清单/虚构网络清单.txt"},
        )
        assert uploaded.status_code == 201, uploaded.text
        record_id = uploaded.json()["recordId"]
        detail = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
        hits = [(hit["label"], hit["value"], hit["alias"]) for hit in detail["hits"]]
        assert len(hits) == 2
        assert hits[0][:2] == ("url", url) and hits[0][2].startswith("〈网址")
        assert hits[1][:2] == ("ipv6", ipv6) and hits[1][2].startswith("〈IPv6 地址")
        url_alias, ipv6_alias = hits[0][2], hits[1][2]

        exported_response = client.post(f"/api/projects/{project_id}/exports")
        assert exported_response.status_code == 201, exported_response.text
        exported = exported_response.json()
        export_id = exported["exportId"]
        mapping_response = client.get(
            f"/api/projects/{project_id}/exports/{export_id}/mapping"
        )
        assert mapping_response.status_code == 200
        assert "portal.example.test" not in mapping_response.text
        assert ipv6 not in mapping_response.text
        download = client.get(
            f"/api/projects/{project_id}/exports/{export_id}/files/{record_id}"
        )
        assert download.status_code == 200
        redacted = download.content.decode("utf-8")
        assert url_alias in redacted and ipv6_alias in redacted
        assert url not in redacted and ipv6 not in redacted
        restored = client.post(
            f"/api/projects/{project_id}/restore",
            json={"exportId": export_id, "text": f"回执：{url_alias} / {ipv6_alias}。"},
        )
        assert restored.status_code == 200, restored.text
        assert restored.json()["text"] == f"回执：{url} / {ipv6}。"
