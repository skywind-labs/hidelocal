"""项目级规则 DSL：安全子集校验、白名单抑制与编译缓存。

自定义规则以 JSON 存储，不是可执行脚本。正则仅允许有界模式；编译和匹配都带异常处理，
并由调用方传入统一超时预算。扩展内置规则与自定义规则都必须显式启用。
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
from typing import Any

import regex

from ..detectors.regex_safe import compile_safe, finditer_bounded
from .contracts import Candidate
from .errors import AppError
from .rules import EXTENDED_BUILTIN_RULES, RULE_CATEGORIES, all_builtin_rules


_FORBIDDEN = (
    re.compile(r"\\[1-9]"),                 # 数字反向引用
    re.compile(r"\(\?(?:R|0|[1-9]|P=|&|\()"),  # 递归/子程序/命名回引/条件
    re.compile(r"\\g<"),                    # 正则引擎反向引用
    re.compile(r"\(\?[^)]*\)[+*{]"),         # 对零宽断言等直接量化
    re.compile(r"\([^()]*[+*][^()]*\)[+*{]"),  # 典型嵌套量词
)
_GROUP_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_C = regex


def _reject_pattern(pattern: str) -> regex.Pattern[str]:
    if not isinstance(pattern, str) or not pattern.strip():
        raise AppError("自定义模式需为非空文本", code="INVALID_RULE", status_code=422)
    if len(pattern) > 256:
        raise AppError("自定义模式最多 256 个字符", code="INVALID_RULE", status_code=422)
    if any(bad.search(pattern) for bad in _FORBIDDEN):
        raise AppError("自定义模式包含不受支持的反向引用、递归或重叠量词", code="INVALID_RULE", status_code=422)
    safe = compile_safe(pattern, flags=_C.UNICODE)
    try:
        # 编译探针在极小预算内确认模式没有立刻涌现的回溯。
        safe.compiled.search("0" * 64, timeout=0.02)
    except TimeoutError as exc:
        raise AppError("自定义模式回溯代价过高", code="INVALID_RULE", status_code=422) from exc
    return safe.compiled


@dataclass(frozen=True)
class CompiledCustomRule:
    id: str
    label: str
    display_label: str
    pattern: regex.Pattern[str]
    priority: int
    confidence: float
    kind: str
    target: str = "all"
    header: dict[str, Any] | None = None
    category: str = "general"
    enabled: bool = True


_RULE_TARGETS = {"all", "text", "spreadsheet", "docx_table"}
_HEADER_MATCH_TYPES = {"plainText", "wildcard", "regex"}


def _normalize_header(raw_header: Any, target: str) -> dict[str, Any] | None:
    """校验表头作用域：仅与表格目标组合；空 pattern 仅允许 plainText 整列模式。"""
    if raw_header is None:
        return None
    if target not in {"spreadsheet", "docx_table"}:
        raise AppError("表头作用域需配合 spreadsheet 或 docx_table 目标", code="INVALID_RULE", status_code=422)
    if not isinstance(raw_header, dict):
        raise AppError("header 需为对象或 null", code="INVALID_RULE", status_code=422)
    pattern = raw_header.get("pattern", "")
    match_type = raw_header.get("matchType", "plainText")
    search_rows = raw_header.get("searchRows", 1)
    if not isinstance(pattern, str) or len(pattern) > 120 or any(ord(c) < 32 for c in pattern):
        raise AppError("表头 pattern 需为 0–120 个可见字符", code="INVALID_RULE", status_code=422)
    if match_type not in _HEADER_MATCH_TYPES:
        raise AppError("表头 matchType 仅支持 plainText、wildcard 或 regex", code="INVALID_RULE", status_code=422)
    if isinstance(search_rows, bool) or not isinstance(search_rows, int) or not 1 <= search_rows <= 100:
        raise AppError("表头 searchRows 需为 1–100 的整数", code="INVALID_RULE", status_code=422)
    if not pattern:
        if match_type != "plainText":
            raise AppError("空表头 pattern 仅支持 plainText 整列模式", code="INVALID_RULE", status_code=422)
    elif match_type == "regex":
        _reject_pattern(pattern)
    elif match_type == "wildcard":
        if len(pattern) > 120:
            raise AppError("表头 pattern 最多 120 个字符", code="INVALID_RULE", status_code=422)
    return {"pattern": pattern, "matchType": match_type, "searchRows": search_rows}


def normalize_rules(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {"extended": False, "stat_ner": False, "zh_context": True, "disabled_builtin": [], "custom": [], "whitelist": []}
    if not isinstance(raw, dict):
        raise AppError("规则配置格式不合法", code="INVALID_RULE", status_code=422)
    extended = raw.get("extended", False)
    if not isinstance(extended, bool):
        raise AppError("extended 需为布尔值", code="INVALID_RULE", status_code=422)
    stat_ner = raw.get("stat_ner", False)
    if not isinstance(stat_ner, bool):
        raise AppError("stat_ner 需为布尔值", code="INVALID_RULE", status_code=422)
    zh_context = raw.get("zh_context", True)
    if not isinstance(zh_context, bool):
        raise AppError("zh_context 需为布尔值", code="INVALID_RULE", status_code=422)
    source_disabled = raw.get("disabled_builtin", [])
    known_builtin_ids = {rule.id for rule in all_builtin_rules()}
    if not isinstance(source_disabled, list) or len(source_disabled) > len(known_builtin_ids):
        raise AppError("disabled_builtin 需为内置规则 ID 列表", code="INVALID_RULE", status_code=422)
    disabled_out: list[str] = []
    for rule_id in source_disabled:
        if not isinstance(rule_id, str) or rule_id not in known_builtin_ids:
            raise AppError("disabled_builtin 包含未知的内置规则 ID", code="INVALID_RULE", status_code=422)
        if rule_id not in disabled_out:
            disabled_out.append(rule_id)
    custom_out: list[dict[str, Any]] = []
    source_custom = raw.get("custom", [])
    if not isinstance(source_custom, list) or len(source_custom) > 100:
        raise AppError("自定义规则需为最多 100 条的列表", code="INVALID_RULE", status_code=422)
    labels: set[str] = set()
    for item in source_custom:
        if not isinstance(item, dict):
            raise AppError("自定义规则项格式不合法", code="INVALID_RULE", status_code=422)
        label = item.get("label", "")
        display = (item.get("displayLabel") or "").strip()
        pattern = item.get("pattern", "")
        kind = item.get("kind", "regex")
        if not isinstance(label, str) or not _GROUP_NAME.match(label):
            raise AppError("规则标识需为小写字母开头的 1–32 位字母数字下划线", code="INVALID_RULE", status_code=422)
        if not isinstance(display, str) or not 1 <= len(display) <= 24 or any(ord(c) < 32 for c in display) or any(c in "<>〈〉" for c in display):
            raise AppError("规则显示名需为 1–24 个可见字符且不含尖括号", code="INVALID_RULE", status_code=422)
        if kind not in {"regex", "keyword"}:
            raise AppError("自定义规则 kind 仅支持 regex 或 keyword", code="INVALID_RULE", status_code=422)
        if label in labels:
            raise AppError("同一项目自定义规则标识需唯一", code="INVALID_RULE", status_code=422)
        priority = item.get("priority", 75)
        confidence = item.get("confidence", 0.9)
        target = item.get("target", "all")
        if target not in _RULE_TARGETS:
            raise AppError("规则 target 仅支持 all、text、spreadsheet 或 docx_table", code="INVALID_RULE", status_code=422)
        category = item.get("category", "general")
        if category not in RULE_CATEGORIES or category == "vehicle_info":
            raise AppError("规则 category 不在支持的分类范围内", code="INVALID_RULE", status_code=422)
        enabled = item.get("enabled", True)
        if not isinstance(enabled, bool):
            raise AppError("规则 enabled 需为布尔值", code="INVALID_RULE", status_code=422)
        header = _normalize_header(item.get("header"), target)
        if isinstance(priority, bool) or not isinstance(priority, int) or not 1 <= priority <= 150:
            raise AppError("规则 priority 需为 1–150 的整数", code="INVALID_RULE", status_code=422)
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0.5 <= float(confidence) <= 1:
            raise AppError("规则 confidence 需在 0.5–1 之间", code="INVALID_RULE", status_code=422)
        if kind == "keyword":
            if not isinstance(pattern, str) or not pattern.strip() or len(pattern) > 120:
                raise AppError("关键词规则需为 1–120 个字符", code="INVALID_RULE", status_code=422)
            _reject_pattern(regex.escape(pattern))
            stored_pattern = pattern
        else:
            _reject_pattern(pattern)
            stored_pattern = pattern
        labels.add(label)
        rule_id = "custom:" + hashlib.sha256(f"{label}\x00{stored_pattern}".encode()).hexdigest()[:12]
        supplied_id = item.get("id")
        if supplied_id is not None and supplied_id != rule_id:
            raise AppError("规则 ID 与规则内容不一致", code="INVALID_RULE_ID", status_code=422)
        custom_out.append({
            "id": rule_id,
            "label": label, "displayLabel": display, "pattern": stored_pattern, "kind": kind,
            "priority": priority, "confidence": float(confidence),
            "target": target, "header": header, "category": category, "enabled": enabled,
        })
    whitelist_out: list[dict[str, str]] = []
    source_white = raw.get("whitelist", [])
    if not isinstance(source_white, list) or len(source_white) > 200:
        raise AppError("白名单需为最多 200 条的列表", code="INVALID_RULE", status_code=422)
    for item in source_white:
        if isinstance(item, str):
            item = {"pattern": item, "kind": "literal"}
        if not isinstance(item, dict):
            raise AppError("白名单项格式不合法", code="INVALID_RULE", status_code=422)
        pat = item.get("pattern", "")
        kind = item.get("kind", "literal")
        if kind not in {"literal", "regex"}:
            raise AppError("白名单 kind 仅支持 literal 或 regex", code="INVALID_RULE", status_code=422)
        if not isinstance(pat, str) or not pat or len(pat) > 256:
            raise AppError("白名单模式需为 1–256 个字符", code="INVALID_RULE", status_code=422)
        if kind == "regex":
            _reject_pattern(pat)
        whitelist_out.append({"pattern": pat, "kind": kind})
    return {
        "extended": extended,
        "stat_ner": stat_ner,
        "zh_context": zh_context,
        "disabled_builtin": disabled_out,
        "custom": custom_out,
        "whitelist": whitelist_out,
    }


_COMPILED_KEYS: list[tuple[str, Any]] = []
_COMPILED_CUSTOM: dict[str, list[CompiledCustomRule]] = {}


def compile_project_rules(rules: dict[str, Any] | None) -> tuple[list[CompiledCustomRule], list[tuple[regex.Pattern[str], str]]]:
    rules = rules or {"extended": False, "disabled_builtin": [], "custom": [], "whitelist": []}
    key = repr((rules.get("extended"), rules.get("custom"), rules.get("whitelist")))
    custom = _COMPILED_CUSTOM.get(key)
    if custom is None:
        custom = []
        for item in rules.get("custom", []):
            pat = regex.compile(regex.escape(item["pattern"]), regex.IGNORECASE | regex.UNICODE) if item["kind"] == "keyword" else _reject_pattern(item["pattern"])
            target = item.get("target", "all")
            if target not in _RULE_TARGETS:
                target = "all"
            header = item.get("header")
            if not isinstance(header, dict):
                header = None
            custom.append(CompiledCustomRule(
                item["id"], item["label"], item["displayLabel"], pat,
                int(item.get("priority", 75)), float(item.get("confidence", 0.9)),
                item["kind"], target, header, item.get("category", "general"), bool(item.get("enabled", True)),
            ))
        if len(_COMPILED_CUSTOM) > 128:
            _COMPILED_CUSTOM.clear()
        _COMPILED_CUSTOM[key] = custom
    whitelist: list[tuple[regex.Pattern[str], str]] = []
    for item in rules.get("whitelist", []):
        pat = regex.compile(regex.escape(item["pattern"]), regex.IGNORECASE | regex.UNICODE) if item["kind"] == "literal" else _reject_pattern(item["pattern"])
        whitelist.append((pat, item["kind"]))
    return custom, whitelist


def extended_rules() -> tuple:
    return EXTENDED_BUILTIN_RULES


def detect_custom(
    text: str,
    unit_id: str,
    rules: dict[str, Any] | None,
    *,
    allowed_rule_ids: set[str] | None = None,
) -> tuple[list[Candidate], list[tuple[int, int]]]:
    compiled, whitelist = compile_project_rules(rules)
    hits: list[Candidate] = []
    masked: list[tuple[int, int]] = []
    for pat, kind in whitelist:
        for m in finditer_bounded(pat, text, timeout=0.15):
            if m.end() > m.start():
                masked.append((m.start(), m.end()))
    for rule in compiled:
        if not rule.enabled:
            continue
        # 带作用域的规则只通过 build_rule_scope_map 给出的单元白名单生效；
        # 直接调用 detect_custom 而无范围上下文时只运行默认全域规则。
        if allowed_rule_ids is None:
            if rule.target != "all" or rule.header is not None:
                continue
        elif rule.id not in allowed_rule_ids:
            continue
        for m in finditer_bounded(rule.pattern, text, timeout=0.15):
            if m.end() <= m.start():
                continue
            if any(m.start() < we and ws < m.end() for ws, we in masked):
                continue
            specificity = 1 if (rule.target != "all" or rule.header is not None) else 0
            hits.append(Candidate(
                unit_id=unit_id, start=m.start(), end=m.end(), label=rule.label,
                display_label=rule.display_label, source="custom_rule", confidence=rule.confidence,
                rule_id=rule.id, priority=rule.priority, specificity=specificity,
            ))
    return hits, masked


def _header_matcher(header: dict[str, Any]):
    """返回对整个表头单元格归一化文本的匹配函数。"""
    pattern = header.get("pattern", "")
    match_type = header.get("matchType", "plainText")
    if match_type == "plainText":
        wanted = pattern.strip().casefold()
        if not wanted:
            # 空 pattern 的整列模式在选择阶段单独处理，不用于匹配具体表头。
            return lambda _value: False
        return lambda value: value.strip().casefold() == wanted
    if match_type == "wildcard":
        translated = "^" + "".join(".*" if ch == "*" else re.escape(ch) for ch in pattern.strip()) + "$"
        compiled = regex.compile(translated, regex.IGNORECASE | regex.UNICODE)
        return lambda value: compiled.fullmatch(value.strip(), timeout=0.05) is not None
    if match_type == "regex":
        compiled = _reject_pattern(pattern)
        return lambda value: compiled.fullmatch(value.strip(), timeout=0.05) is not None
    return lambda _value: False


def build_rule_scope_map(units: list[Any], rules: dict[str, Any] | None) -> dict[str, set[str]] | None:
    """为每个文本单元计算可见的自定义规则 id。

    返回 None 表示配置中没有带作用域的规则，调用方无需改变原有检测路径。
    表头始终按整个单元格匹配；只对命中列中位于已识别表头之后的数据行生效。
    空 plainText pattern 表示整列：所有列的数据行从 searchRows 之后开始。
    """
    if not rules or not rules.get("custom"):
        return None
    compiled, _ = compile_project_rules(rules)
    compiled = [rule for rule in compiled if rule.enabled]
    restricted = [rule for rule in compiled if rule.target != "all" or rule.header is not None]
    if not restricted:
        return None
    base_allowed = {rule.id for rule in compiled if rule.target == "all" and rule.header is None}
    allowed: dict[str, set[str]] = {unit.id: set(base_allowed) for unit in units}
    table_units: list[Any] = []
    loose_text_units: list[Any] = []
    for unit in units:
        meta = getattr(unit, "meta", None) or {}
        if unit.kind == "xlsx_cell":
            if meta.get("sheet_id") and isinstance(meta.get("row"), int) and isinstance(meta.get("col"), int):
                table_units.append(unit)
        elif unit.kind == "docx_paragraph" and meta.get("table_id"):
            if isinstance(meta.get("row"), int) and isinstance(meta.get("col"), int):
                table_units.append(unit)
        elif unit.kind in {"text", "pdf_page_text", "pdf_ocr_text", "docx_paragraph"}:
            loose_text_units.append(unit)
    groups: dict[tuple[str, str], list[Any]] = {}
    for unit in table_units:
        meta = unit.meta
        carrier = "spreadsheet" if unit.kind == "xlsx_cell" else "docx_table"
        group_id = str(meta.get("sheet_id") if carrier == "spreadsheet" else meta.get("table_id"))
        groups.setdefault((carrier, group_id), []).append(unit)

    for rule in restricted:
        if rule.target == "text":
            for unit in loose_text_units:
                allowed[unit.id].add(rule.id)
            continue
        if rule.target not in {"spreadsheet", "docx_table"}:
            continue
        for (carrier, _group_id), members in groups.items():
            if carrier != rule.target:
                continue
            header = rule.header
            if header is None:
                for unit in members:
                    allowed[unit.id].add(rule.id)
                continue
            search_rows = int(header.get("searchRows", 1))
            pattern = str(header.get("pattern", ""))
            if not pattern and header.get("matchType", "plainText") == "plainText":
                # 整列模式：不解析任何表头，前 searchRows 行视为表头区，其余行全部生效。
                for unit in members:
                    if unit.meta["row"] >= search_rows:
                        allowed[unit.id].add(rule.id)
                continue
            matcher = _header_matcher(header)
            matched_cols: dict[int, int] = {}
            for unit in members:
                row = unit.meta["row"]
                if row >= search_rows:
                    continue
                try:
                    matched = matcher(unit.text)
                except TimeoutError:
                    matched = False
                if matched:
                    col = unit.meta["col"]
                    matched_cols[col] = max(matched_cols.get(col, -1), row)
            for unit in members:
                header_row = matched_cols.get(unit.meta["col"])
                if header_row is not None and unit.meta["row"] > header_row:
                    allowed[unit.id].add(rule.id)
    return allowed


def whitelist_spans(text: str, rules: dict[str, Any] | None) -> list[tuple[int, int]]:
    if not text or not rules or not rules.get("whitelist"):
        return []
    _, whitelist = compile_project_rules(rules)
    spans: list[tuple[int, int]] = []
    for pat, _ in whitelist:
        for m in finditer_bounded(pat, text, timeout=0.15):
            if m.end() > m.start():
                spans.append((m.start(), m.end()))
    return spans
