from __future__ import annotations

from ..detectors.keywords import detect_keywords
from ..detectors.label_ner import detect_labeled_entities
from ..detectors.regex_safe import compile_safe, finditer_bounded
from ..detectors.validators_zh import validate_candidate
from .contracts import Candidate
from .rules import BUILTIN_RULES, EXTENDED_BUILTIN_RULES
from .rule_dsl import detect_custom, whitelist_spans


_COMPILED_BUILTINS = [(rule, compile_safe(rule.pattern)) for rule in BUILTIN_RULES]
_COMPILED_EXTENDED = [(rule, compile_safe(rule.pattern)) for rule in EXTENDED_BUILTIN_RULES]


def _merge_candidates(candidates: list[Candidate]) -> list[Candidate]:
    """确定性合并重叠候选，按风险证据强度而非起始偏移分配重叠区间。

    优先级顺序：确定性内置规则（已做格式/校验位验证）→ 用户显式自定义规则/关键词
    → 启发式/本地统计候选；同一层内先比较显式作用域，再比较覆盖长度、规则优先级、
    置信度，最后才用起点与规则 ID 做稳定排序。被重叠跳过的较短命中不进入审阅列表。
    """
    def tier(candidate: Candidate) -> int:
        if candidate.source == "builtin" and candidate.rule_id.startswith("builtin:"):
            return 3
        if candidate.source in {"custom_rule", "custom_keyword"}:
            return 2
        return 1

    def rank(candidate: Candidate) -> tuple:
        return (
            -tier(candidate),
            -candidate.specificity,
            -(candidate.end - candidate.start),
            -candidate.priority,
            -candidate.confidence,
            candidate.start,
            candidate.label,
            candidate.rule_id,
        )

    ordered = sorted(candidates, key=rank)
    accepted: list[Candidate] = []
    seen: set[tuple[int, int, str]] = set()
    for candidate in ordered:
        if candidate.end <= candidate.start:
            continue
        marker = (candidate.start, candidate.end, candidate.label)
        if marker in seen:
            continue
        if any(candidate.start < other.end and other.start < candidate.end for other in accepted):
            continue
        accepted.append(candidate)
        seen.add(marker)
    return sorted(accepted, key=lambda c: (c.start, c.end, c.label, c.rule_id))


def detect_text(
    text: str,
    unit_id: str,
    keywords: list[str],
    rules: dict | None = None,
    *,
    allowed_rule_ids: set[str] | None = None,
) -> list[Candidate]:
    if not text:
        return []
    candidates: list[Candidate] = []
    disabled_builtin = set((rules or {}).get("disabled_builtin") or [])
    patterns = list(_COMPILED_BUILTINS)
    if rules and rules.get("extended"):
        patterns.extend(_COMPILED_EXTENDED)
    for rule, pattern in patterns:
        if rule.id in disabled_builtin:
            continue
        for match in finditer_bounded(pattern.compiled, text):
            if match.end() <= match.start():
                continue
            value = text[match.start() : match.end()]
            if not validate_candidate(rule.validator, value):
                continue
            candidates.append(
                Candidate(
                    unit_id=unit_id,
                    start=match.start(),
                    end=match.end(),
                    label=rule.label,
                    display_label=rule.display_label,
                    source="builtin",
                    confidence=rule.confidence,
                    rule_id=rule.id,
                    priority=rule.priority,
                )
            )
    # 可选扩展弱识别：只认显式“标签：值”，不启用模型、不访问外网。
    if rules and rules.get("extended"):
        candidates.extend(detect_labeled_entities(text, unit_id))
    statistical: list[Candidate] = []
    if rules and rules.get("stat_ner"):
        # 可选、随包分发的离线线性统计模型；首次启用时才加载，默认关闭不影响确定性 P0。
        from ..detectors.stat_ner import detect_statistical_entities

        statistical = detect_statistical_entities(text, unit_id)
    # V2 中文上下文识别默认随项目启用。这里要求显式规则结构：旧调用方不传
    # rules 时仍保持 P0 的纯正则行为；项目载入/新建统一走 normalize_rules。
    if rules and rules.get("zh_context"):
        from ..detectors.zh_entities import detect_zh_entities

        statistical_spans = {
            (c.start, c.end, c.label)
            for c in statistical
            if c.label in {"person_name", "organization"}
        }
        contextual = detect_zh_entities(text, unit_id)
        # 用户显式启用统计 NER 时保留其原有类别（兼容既有策略/审阅与测试）；
        # 对完全相同的实体区间不再叠加启发式别名。默认仅启用中文上下文时
        # 仍使用独立的 person_mention/organization_mention 类别。
        candidates.extend(
            c for c in contextual
            if not (
                c.label == "person_mention"
                and (c.start, c.end, "person_name") in statistical_spans
            )
            and not (
                c.label in {"organization_mention", "organization"}
                and (c.start, c.end, "organization") in statistical_spans
            )
        )
    candidates.extend(statistical)
    if keywords:
        candidates.extend(detect_keywords(text, unit_id, keywords))
    if rules and rules.get("custom"):
        custom, _ = detect_custom(text, unit_id, rules, allowed_rule_ids=allowed_rule_ids)
        candidates.extend(custom)
    white = whitelist_spans(text, rules)
    if white:
        candidates = [c for c in candidates if not any(c.start < we and ws < c.end for ws, we in white)]
    return _merge_candidates(candidates)
