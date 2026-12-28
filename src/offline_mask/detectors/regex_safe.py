from __future__ import annotations

from dataclasses import dataclass

import regex

from ..domain.errors import AppError


@dataclass(frozen=True)
class SafePattern:
    pattern: str
    compiled: regex.Pattern[str]


MAX_PATTERN_LENGTH = 512


def compile_safe(pattern: str, flags: int = regex.UNICODE) -> SafePattern:
    """编译受控规则。

    P0 只编译仓库内置模式；依旧限制长度以降低误用风险，并在匹配时加超时。
    """

    if not isinstance(pattern, str) or not pattern or len(pattern) > MAX_PATTERN_LENGTH:
        raise AppError("规则模式长度不合法", code="INVALID_RULE", status_code=400)
    try:
        compiled = regex.compile(pattern, flags)
    except regex.error as exc:
        raise AppError("规则模式无法编译", code="INVALID_RULE", status_code=400) from exc
    return SafePattern(pattern=pattern, compiled=compiled)


def finditer_bounded(compiled: regex.Pattern[str], text: str, timeout: float = 0.15):
    try:
        return list(compiled.finditer(text, timeout=timeout))
    except TimeoutError as exc:
        raise AppError("规则匹配超时，已中止该文本片段", code="RULE_TIMEOUT", status_code=422) from exc
