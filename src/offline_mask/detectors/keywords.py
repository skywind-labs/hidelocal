from __future__ import annotations

import hashlib

import regex

from ..domain.contracts import Candidate
from .regex_safe import finditer_bounded


MAX_KEYWORDS = 200
MAX_KEYWORD_LENGTH = 120


def clean_keywords(values: list[str]) -> list[str]:
    """清理界面提交的自定义关键词，保留输入顺序并去重。"""

    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in values:
        if not isinstance(raw, str):
            continue
        for part in raw.replace("\r", "\n").replace("，", ",").replace("\n", ",").split(","):
            term = part.strip()
            if not term or term in seen:
                continue
            if len(term) > MAX_KEYWORD_LENGTH:
                term = term[:MAX_KEYWORD_LENGTH]
            seen.add(term)
            cleaned.append(term)
            if len(cleaned) >= MAX_KEYWORDS:
                return cleaned
    return cleaned


def detect_keywords(text: str, unit_id: str, keywords: list[str]) -> list[Candidate]:
    hits: list[Candidate] = []
    for term in keywords:
        try:
            pattern = regex.compile(regex.escape(term), regex.IGNORECASE | regex.UNICODE)
        except regex.error:
            continue
        rule_id = "kw_" + hashlib.sha256(term.encode("utf-8")).hexdigest()[:10]
        for match in finditer_bounded(pattern, text):
            if match.end() > match.start():
                hits.append(
                    Candidate(
                        unit_id=unit_id,
                        start=match.start(),
                        end=match.end(),
                        label="custom_keyword",
                        display_label="自定义关键词",
                        source="custom_keyword",
                        confidence=1.0,
                        rule_id=rule_id,
                        priority=80,
                    )
                )
    return hits
