from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .categories import DEFAULT_CATEGORIES


SUPPORTED_FORMATS = ("pdf", "docx", "xlsx", "txt", "md", "csv", "png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp", "gif", "doc", "rtf", "xls", "ppt", "pptx")
REDACTION_MODES = ("alias", "partial", "full", "blank")
# 检测器内容修订号：旧版 Vault 没有金额规则，载入时据此补扫一次；不依赖用户重新导入原件。
CURRENT_DETECTION_REVISION = 4


def utc_now_iso() -> str:
    from datetime import timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Unit:
    """一个可独立审阅的原始文本载体，start/end 以原始文本字符偏移计。"""

    id: str
    kind: str
    label: str
    text: str
    # 可选结构坐标（XLSX 的 sheet/row/col、DOCX 的 table/row/col），供表头作用域规则使用。
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Extraction:
    format: str
    adapter: str
    units: list[Unit] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Candidate:
    unit_id: str
    start: int
    end: int
    label: str
    display_label: str
    source: str
    confidence: float
    rule_id: str
    priority: int = 0
    # 规则冲突消解使用：显式作用域/表头规则的上下文具体度（0 或 1），不进入持久化协议。
    specificity: int = 0
    # v2 contextual recognizers declare high / medium / low explicitly. Existing
    # deterministic rules leave this empty and keep their legacy semantics.
    confidence_level: str = ""
    evidence: str = ""


@dataclass
class Entity:
    entity_id: str
    key: str
    label: str
    display_label: str
    original: str
    alias: str
    fixed: bool = False
    created_at: str = field(default_factory=utc_now_iso)
    source_rule_ids: list[str] = field(default_factory=list)
    first_seen_record: str = ""
    mode: str | None = None


@dataclass
class Hit:
    id: str
    record_id: str
    unit_id: str
    start: int
    end: int
    value: str
    label: str
    display_label: str
    source: str
    rule_id: str
    confidence: float
    entity_key: str
    status: str = "accepted"
    manual: bool = False
    order: int = 0
    mode: str | None = None
    note: str = ""
    # V2 review policy. Defaults preserve old Vault records on load.
    confidence_level: str = "high"
    evidence: str = ""


@dataclass
class Record:
    id: str
    name: str
    relative_path: str
    format: str
    size: int
    sha256: str
    source_path: Path
    extraction: Extraction
    hits: dict[str, Hit] = field(default_factory=dict)
    manual_ids: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)

    def units_by_id(self) -> dict[str, Unit]:
        return {unit.id: unit for unit in self.extraction.units}


@dataclass
class ExportFile:
    record_id: str
    name: str
    relative_path: str
    stored_path: Path
    size: int
    sha256: str
    format: str
    warnings: list[str] = field(default_factory=list)


@dataclass
class ExportRecord:
    id: str
    project_id: str
    created_at: str
    directory: Path
    redacted_dir: Path
    mapping_path: Path
    manifest_path: Path
    files: list[ExportFile]
    warnings: list[str] = field(default_factory=list)
    mapping: dict[str, Any] = field(default_factory=dict)


@dataclass
class Project:
    id: str
    name: str
    created_at: str = field(default_factory=utc_now_iso)
    keywords: list[str] = field(default_factory=list)
    records: dict[str, Record] = field(default_factory=dict)
    entities: dict[str, Entity] = field(default_factory=dict)
    entity_by_id: dict[str, str] = field(default_factory=dict)
    alias_owner: dict[str, str] = field(default_factory=dict)
    label_counters: dict[str, int] = field(default_factory=dict)
    entity_counter: int = 0
    hit_counter: int = 0
    exports: dict[str, ExportRecord] = field(default_factory=dict)
    last_export_id: str | None = None
    revision: int = 0
    runtime_dir: Path | None = None
    index_key: bytes = b""
    mode_default: str = "alias"
    rules: dict[str, Any] = field(default_factory=lambda: {
        "extended": False, "stat_ner": False, "zh_context": True, "disabled_builtin": [], "custom": [], "whitelist": [],
    })
    embedded_media_policy: str = "strip"
    category_selection: list[str] = field(default_factory=lambda: list(DEFAULT_CATEGORIES))
    # 规则配置的轻量版本历史（仅保存用户自建规则与白名单，不复制原件或命中原值）。
    rule_version: int = 0
    rule_history: list[dict[str, Any]] = field(default_factory=list)
    ruleset_meta: dict[str, Any] | None = None
    detection_revision: int = CURRENT_DETECTION_REVISION
