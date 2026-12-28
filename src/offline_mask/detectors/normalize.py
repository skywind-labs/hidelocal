from __future__ import annotations

import unicodedata


def canonical_original(value: str) -> str:
    """实体判等键：NFC + 去首尾空白，不做会改变主体身份的归并。"""

    return unicodedata.normalize("NFC", value).strip()


def compact_digits(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())
