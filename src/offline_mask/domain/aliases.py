from __future__ import annotations

import base64
import hashlib
import hmac
import unicodedata

from ..detectors.normalize import canonical_original
from .errors import AppError


MAX_ALIAS_LENGTH = 80
REDACTION_MODES = ("alias", "partial", "full", "blank")


def validate_mode(mode: str) -> str:
    if mode not in REDACTION_MODES:
        raise AppError("脱敏模式需为 alias、partial、full 或 blank", code="INVALID_MODE", status_code=422)
    return mode


def redacted_value(original: str, alias: str, mode: str) -> str:
    """生成实际写入副本的文本；只有 alias 模式可以参与代号还原。"""

    mode = validate_mode(mode)
    if mode == "alias":
        return alias
    if mode == "blank":
        return ""
    if not original:
        return ""
    if mode == "full":
        return "█" * max(1, min(len(original), 16))
    # partial：保留首尾少量字符便于人工辨认上下文，其余掩码。
    if len(original) <= 2:
        return "█" * len(original)
    if len(original) <= 6:
        return original[0] + "█" * (len(original) - 2) + original[-1]
    keep_left = max(1, len(original) // 5)
    keep_right = min(max(2, len(original) // 6), 4)
    hidden = max(1, len(original) - keep_left - keep_right)
    masked = original[:keep_left] + "█" * hidden + original[-keep_right:]
    # 保证非 alias 模式的结果绝不等同于原文。
    return masked if masked != original else "█" * len(original)


def entity_key(label: str, original: str) -> str:
    return f"{label}\x00{canonical_original(original)}"


def default_alias(display_label: str, seq: int) -> str:
    return f"〈{display_label}{seq}〉"


def subject_key(index_key: bytes, label: str, original: str) -> str:
    """设计契约的带密钥主体索引；映射文件不写入可离线枚举的裸 SHA-256。"""

    material = label.encode("utf-8") + b"\x00" + canonical_original(original).encode("utf-8")
    digest = hmac.new(index_key, material, hashlib.sha256).digest()
    return "hmac-sha256:base64url:" + base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def validate_alias(alias: str, original: str | None = None) -> str:
    if not isinstance(alias, str):
        raise AppError("替换文本必须是文本", code="INVALID_ALIAS", status_code=422)
    cleaned = alias.strip()
    if not cleaned:
        raise AppError("替换文本不能为空", code="INVALID_ALIAS", status_code=422)
    if len(cleaned) > MAX_ALIAS_LENGTH:
        raise AppError(f"替换文本最多 {MAX_ALIAS_LENGTH} 个字符", code="INVALID_ALIAS", status_code=422)
    if any(unicodedata.category(ch)[0] == "C" for ch in cleaned):
        raise AppError("替换文本不能包含控制字符", code="INVALID_ALIAS", status_code=422)
    if any(ch in cleaned for ch in "<>,\r\n\t"):
        raise AppError("替换文本不能包含尖括号、英文逗号或换行制表符", code="INVALID_ALIAS", status_code=422)
    if original is not None and original and original in cleaned:
        raise AppError("替换文本不能包含原始敏感值", code="ALIAS_CONTAINS_ORIGINAL", status_code=422)
    return cleaned
