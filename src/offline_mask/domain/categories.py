"""Unified, backward-compatible category and confidence policy.

Labels remain stable (rules, saved Vaults and the restore mapping depend on them).
Categories are the product-facing grouping, resolved on the server so CLI, API and
UI never maintain separate allow-lists.
"""
from __future__ import annotations

from typing import Any

# Ordered metadata (tuple keeps Python 3.11 compatibility and deterministic JSON).
CATEGORY_DEFINITIONS: tuple[dict[str, Any], ...] = (
    ("person", "人员信息", "姓名及其他可识别到自然人的信息", True, "high", 10),
    ("job_title", "职务信息", "职务、职位、职称等任职信息", True, "medium", 20),
    ("department", "部门信息", "组织内部的部门、科室或业务单元", True, "medium", 30),
    ("organization", "组织机构", "公司、集团、政府、学校、医院等机构名称", True, "medium", 40),
    ("project_name", "项目名称", "具体项目、工程或专项工作的名称", True, "medium", 50),
    ("phone", "手机号", "中国大陆手机号码", True, "low", 60),
    ("landline", "固定电话", "带区号的固定电话", True, "low", 70),
    ("id_card", "身份证号", "居民身份证号码（含校验）", True, "low", 80),
    ("email", "邮箱", "电子邮箱地址", True, "low", 90),
    ("bank_card", "银行卡号", "银行卡号（含 Luhn 校验）", True, "low", 100),
    ("amount", "金额", "带明确币种的金额", True, "low", 110),
    ("address", "地址", "通讯、户籍、办公等地址", True, "medium", 120),
    ("technical_asset", "技术资产", "IP、MAC、URL 等技术标识", True, "medium", 130),
    ("passport", "护照号", "护照号码", True, "medium", 140),
    ("license_plate", "车牌号", "机动车号牌", True, "medium", 150),
    ("vin", "车辆识别码", "车辆 VIN", True, "medium", 160),
    ("credit_code", "统一社会信用代码", "组织机构统一社会信用代码", True, "medium", 170),
    ("custom", "自定义规则 / 关键词", "用户为本项目配置的规则和关键词", True, "medium", 180),
    ("manual", "手动标注", "人工在原文上补充的脱敏范围", True, "high", 190),
    ("other", "其他信息", "关系、自定义标签或其他未归类信息", True, "medium", 200),
)
CATEGORY_IDS = tuple(item[0] for item in CATEGORY_DEFINITIONS)
DEFAULT_CATEGORIES = list(CATEGORY_IDS)

# `person_name` predates V2. It stays the persisted label displayed as 姓名.
_LABEL_CATEGORY = {
    "person_name": "person",
    "person_mention": "person",
    "organization_mention": "organization",
    "project_name_context": "project_name",
    "relationship": "person",
    "ipv4": "technical_asset", "ipv6": "technical_asset", "mac": "technical_asset", "url": "technical_asset",
    "phone": "phone", "landline": "landline", "id_card": "id_card", "email": "email",
    "bank_card": "bank_card", "amount": "amount", "address": "address",
    "job_title": "job_title", "department": "department", "organization": "organization",
    "project_name": "project_name", "passport": "passport", "license_plate": "license_plate",
    "vin": "vin", "credit_code": "credit_code", "custom_keyword": "custom", "manual": "manual",
}
CATEGORY_LABELS = {item[0]: item[1] for item in CATEGORY_DEFINITIONS}


def category_for(label: str, source: str = "") -> str:
    if label in _LABEL_CATEGORY:
        # A user-defined rule may choose one of the legacy rule labels; keep the
        # specific technical category for its well-known identifiers.
        return _LABEL_CATEGORY[label]
    if label in CATEGORY_LABELS:
        return label
    if source in {"custom_rule", "custom_keyword"}:
        return "custom"
    return "other"


def category_catalog() -> list[dict[str, Any]]:
    return [
        {
            "id": cid, "label": label, "description": description,
            "defaultSelected": default, "riskHint": risk, "order": order,
        }
        for cid, label, description, default, risk, order in CATEGORY_DEFINITIONS
    ]


def normalize_category_selection(raw: Any) -> list[str]:
    """Unknown IDs are ignored for forward compatibility; order follows catalog."""
    if not isinstance(raw, (list, tuple)):
        return list(DEFAULT_CATEGORIES)
    chosen = {item for item in raw if isinstance(item, str) and item in CATEGORY_LABELS}
    return [cid for cid in CATEGORY_IDS if cid in chosen]


def review_level(candidate: Any) -> str:
    """high / medium / low. New contextual candidates set it explicitly.

    Deterministic v1 candidates lacked a level. They retain their established
    accepted/rejected semantics (legacy compatibility), while every v2
    heuristic declares its evidence level.
    """
    explicit = getattr(candidate, "confidence_level", "")
    if explicit in {"high", "medium", "low"}:
        return explicit
    if float(getattr(candidate, "confidence", 0.0)) >= 0.9:
        return "high"
    # Legacy opt-in recognizers (explicit labels/statistical model) were
    # reviewed as accepted on import; do not silently change old Vaults.
    return "high"


def status_for(candidate: Any) -> str:
    return {"high": "accepted", "medium": "pending_review", "low": "suggestion"}.get(review_level(candidate), "pending_review")


def normalize_label_status(status: str | None) -> str:
    if status in {"accepted", "rejected", "pending_review", "suggestion"}:
        return status
    return "accepted" if status is None else str(status)
