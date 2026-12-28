from __future__ import annotations

import ipaddress
import re
from datetime import date
from urllib.parse import urlsplit

from .normalize import compact_digits


_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CHECK = "10X98765432"


def luhn_valid(number: str) -> bool:
    digits = compact_digits(number)
    if not digits.isdigit():
        return False
    total = 0
    parity = len(digits) % 2
    for index, char in enumerate(digits):
        n = int(char)
        if index % 2 == parity:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def luhn_check_digit(prefix: str) -> str:
    """给出合法 Luhn 校验位；仅用于生成合成测试号码。"""

    base = compact_digits(prefix)
    for digit in "0123456789":
        if luhn_valid(base + digit):
            return digit
    raise ValueError("无法计算 Luhn 校验位")


def cn_id_valid(value: str) -> bool:
    candidate = value.strip().upper()
    if len(candidate) != 18:
        return False
    if not (candidate[:17].isdigit() and (candidate[-1].isdigit() or candidate[-1] == "X")):
        return False
    try:
        date(int(candidate[6:10]), int(candidate[10:12]), int(candidate[12:14]))
    except ValueError:
        return False
    if date(int(candidate[6:10]), int(candidate[10:12]), int(candidate[12:14])) > date.today():
        return False
    checksum = _ID_CHECK[sum(int(candidate[i]) * _ID_WEIGHTS[i] for i in range(17)) % 11]
    return candidate[-1] == checksum


def cn_id_check_digit(prefix17: str) -> str:
    if len(prefix17) != 17 or not prefix17.isdigit():
        raise ValueError("身份证前 17 位必须是数字")
    return _ID_CHECK[sum(int(prefix17[i]) * _ID_WEIGHTS[i] for i in range(17)) % 11]


def cn_mobile_valid(value: str) -> bool:
    digits = compact_digits(value)
    if digits.startswith("0086"):
        digits = digits[4:]
    elif digits.startswith("86") and len(digits) == 13:
        digits = digits[2:]
    return len(digits) == 11 and digits[0] == "1" and digits[1] in "3456789"


def email_valid(value: str) -> bool:
    local, sep, domain = value.partition("@")
    if not sep or not local or not domain or "." not in domain:
        return False
    if domain.startswith(("-", ".")) or domain.endswith(("-", ".")):
        return False
    if ".." in value:
        return False
    return True


_AMOUNT_PREFIX = re.compile(r"^\s*(?:人民币|(?:rmb|cny|usd|hkd|eur|gbp|jpy)|[¥￥$€£])\s*", re.IGNORECASE)
_AMOUNT_SUFFIX = re.compile(r"\s*(?:亿元|万元|亿美元|万美元|千万元|百万元|十万元|千万|百万|十万|千元|百元|十元|亿|万|元|美元|港元|港币|欧元|英镑|日元|人民币)(?:人民币)?整?\s*$")
_AMOUNT_BODY = re.compile(r"^[-−－+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$")


def amount_valid(value: str) -> bool:
    """验证候选是否为一个完整的、带明确货币标记的数值金额。"""

    if not value or any(ch in "\r\n" for ch in value):
        return False
    stripped = _AMOUNT_PREFIX.sub("", value, count=1)
    has_prefix = stripped != value
    body = stripped.strip()
    suffix = _AMOUNT_SUFFIX.search(body)
    if suffix is None and not has_prefix:
        return False
    number = (body[: suffix.start()] if suffix is not None else body).strip()
    if not _AMOUNT_BODY.fullmatch(number):
        return False
    return True


def validate_candidate(validator: str, value: str) -> bool:
    if validator == "cn_mobile":
        return cn_mobile_valid(value)
    if validator == "cn_id":
        return cn_id_valid(value)
    if validator == "email":
        return email_valid(value)
    if validator == "amount":
        return amount_valid(value)
    if validator == "bank_luhn":
        digits = compact_digits(value)
        return 16 <= len(digits) <= 19 and luhn_valid(digits)
    if validator == "cn_landline":
        digits = compact_digits(value)
        return 10 <= len(digits) <= 12 and digits.startswith("0")
    if validator == "cn_passport":
        return len(value) == 9 and value[0] in "EeGg" and value[1:].isdigit()
    if validator == "cn_plate":
        return 7 <= len(value) <= 8 and "\u4e00" <= value[0] <= "\u9fff" and value[1].isalpha()
    if validator == "vin":
        return len(value) == 17 and value.isascii() and value.isalnum() and not any(c in "IOQ" for c in value.upper())
    if validator == "ipv4":
        parts = value.split(".")
        return len(parts) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 for p in parts)
    if validator == "mac":
        return len(value) == 17 and all(ch in "0123456789abcdefABCDEF:-" for ch in value)
    if validator == "credit_code":
        alphabet = "0123456789ABCDEFGHJKLMNPQRTUWXY"
        weights = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)
        if len(value) != 18 or any(ch not in alphabet for ch in value):
            return False
        total = sum(alphabet.index(value[i]) * weights[i] for i in range(17))
        check = alphabet[(31 - total % 31) % 31]
        return value[-1] == check
    if validator == "url":
        if not value or len(value) > 2048 or any(ch.isspace() for ch in value):
            return False
        try:
            parsed = urlsplit(value if "://" in value else f"http://{value}")
            host = parsed.hostname
            _ = parsed.port
        except ValueError:
            return False
        if parsed.scheme.lower() not in ("http", "https", "ftp") or not host:
            return False
        if host.startswith((".", "-")) or host.endswith((".", "-")) or ".." in host:
            return False
        try:
            ipaddress.ip_address(host)
            return True
        except ValueError:
            pass
        return "." in host or host == "localhost"
    if validator == "ipv6":
        if ":" not in value:
            return False
        try:
            ipaddress.IPv6Address(value.split("%", 1)[0])
            return True
        except ValueError:
            return False
    return False
