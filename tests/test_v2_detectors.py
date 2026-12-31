from __future__ import annotations

from pathlib import Path

import pytest

from offline_mask.detectors.zh_entities import clear_config_cache, detect_zh_entities
from scripts.evaluate_zh_entities import DEFAULT_DATASET, evaluate, load_jsonl


def _surfaces(text: str, label: str | None = None) -> list[str]:
    clear_config_cache()
    return [text[hit.start:hit.end] for hit in detect_zh_entities(text, "pytest") if label is None or hit.label == label]


@pytest.mark.parametrize(
    ("text", "surface", "label"),
    [
        # Name-internal 为/和/任 must not be mistaken for sentence particles.
        ("华为技术有限公司是合作单位。", "华为技术有限公司", "organization_mention"),
        ("清华大学与北京协和医院开展合作。", "北京协和医院", "organization_mention"),
        ("信任科技有限公司是合作方。", "信任科技有限公司", "organization_mention"),
        # 建设/运营 are common business verbs but also occur inside names.
        ("中国建设银行提供结算服务。", "中国建设银行", "organization_mention"),
        ("运营管理部负责日常运营。", "运营管理部", "department"),
        ("华信数字化运营项目正式启动。", "华信数字化运营项目", "project_name_context"),
        # Lists, title attachments and role/name boundaries.
        ("张伟、李娜分别担任财务部部长和审计部副部长。", "张伟", "person_mention"),
        ("张伟、李娜分别担任财务部部长和审计部副部长。", "李娜", "person_mention"),
        ("张伟、李娜分别担任财务部部长和审计部副部长。", "审计部", "department"),
        ("王芳、赵刚和孙丽共同负责该项目。", "孙丽", "person_mention"),
        ("王芳任财务部副经理。", "副经理", "job_title"),
        ("王芳任财务部副经理。", "财务部", "department"),
        ("总经理办公室负责日常协调。", "总经理办公室", "department"),
        ("信息化建设一期工程已启动。", "信息化建设一期工程", "project_name_context"),
    ],
)
def test_regression_surface_is_detected_with_exact_label(text, surface, label):
    assert surface in _surfaces(text, label)


@pytest.mark.parametrize(
    "text",
    [
        "财务负责人由公司任命。",
        "华信集团旗下华信能源有限公司承建该项目。",
        "该项目由星河公司负责实施。",
        "相关负责人应当签字确认。",
        "该方案已经董事会审议通过。",
        "请将文件发送至办公室。",
        "全体员工应遵守公司制度。",
        "技术部门应当加强管理。",
        "各部门应当加强项目管理工作。",
    ],
)
def test_boundary_regressions_do_not_create_adjacent_false_entities(text):
    hits = _surfaces(text)
    # Each sentence may contain the true entity, but never the old merged spans.
    for bad in ("人由公司", "项目由星河公司", "限公司承建该项目", "文件发送至办公室", "全体员工应遵守公司", "部门负责人", "董事会"):
        assert bad not in hits


@pytest.mark.parametrize("text", ["研发部", "设计部", "财务部"])
def test_bare_roster_cell_is_not_enough_to_mark_a_department(text):
    # The legacy DOCX fixture contains these as isolated cells in a roster.
    # They are ambiguous without a role/structure/responsibility context.
    assert _surfaces(text) == []
    # A list of departments in the same unit does have list evidence.
    assert "研发部" in _surfaces("财务部、审计部、研发部")


def test_relationship_prefix_is_not_part_of_organization_name():
    text = "合作方为上海云栖信息科技有限公司。"
    assert _surfaces(text, "organization_mention") == ["上海云栖信息科技有限公司"]
    assert _surfaces(text) == ["上海云栖信息科技有限公司"]


def test_synthetic_entity_benchmark_and_negative_suite():
    path = Path(DEFAULT_DATASET)
    records = load_jsonl(path)
    assert sum(bool(item["entities"]) for item in records) >= 40
    assert sum(not item["entities"] for item in records) >= 30
    result = evaluate(records)
    # Guard against regression, not a claim of real-world accuracy: this is a
    # small authored synthetic set. Stage-4 authorized real evaluation is separate.
    assert result["overall"]["precision"] >= 0.98
    assert result["overall"]["recall"] >= 0.98
    assert result["overall"]["fp"] == 0
    assert result["overall"]["fn"] == 0
    assert result["negative_sentences"]["clean_pass_rate"] >= 0.95
    assert all(item["support"] > 0 for item in result["by_label"].values())
