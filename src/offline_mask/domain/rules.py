from __future__ import annotations

from dataclasses import dataclass


LABEL_DISPLAY: dict[str, str] = {
    "phone": "手机号",
    "amount": "金额",
    "id_card": "身份证号",
    "email": "邮箱",
    "bank_card": "银行卡号",
    "custom_keyword": "自定义关键词",
    "manual": "手动标注",
    "landline": "固定电话",
    "passport": "护照号",
    "license_plate": "车牌号",
    "vin": "车辆识别代号",
    "ipv4": "IPv4 地址",
    "mac": "MAC 地址",
    "credit_code": "统一社会信用代码",
    "url": "网址",
    "ipv6": "IPv6 地址",
    "person_name": "姓名",
    "organization": "机构",
    "address": "地址",
}


@dataclass(frozen=True)
class BuiltinRule:
    id: str
    label: str
    display_label: str
    pattern: str
    priority: int
    confidence: float
    validator: str


# 金额识别要求明确的货币标记：单位为「万」时也要求紧跟数字，避免把所有数字都当作金额。
# 支持千分位、小数、正负号、人民币/常见币种前缀与后缀，以及文内常见的空格。
_AMOUNT_PREFIX = r"(?:人民币|(?i:rmb|cny|usd|hkd|eur|gbp|jpy)|[¥￥$€£])\s*"
_AMOUNT_NUMBER = r"(?<![\d.,])[-−－+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_AMOUNT_UNIT = r"(?:亿元|万元|亿美元|万美元|千万元|百万元|十万元|千万|百万|十万|千元|百元|十元|亿|万|元|美元|港元|港币|欧元|英镑|日元|人民币)(?:人民币)?(?:整)?"
_AMOUNT_GAP = r"[ \t\u00a0\u3000]*"
AMOUNT_PATTERN = (
    r"(?:" + _AMOUNT_PREFIX + _AMOUNT_NUMBER + r"(?:" + _AMOUNT_GAP + _AMOUNT_UNIT + r")?"
    r"|" + _AMOUNT_NUMBER + _AMOUNT_GAP + _AMOUNT_UNIT + r")(?!素)(?![0-9.,])"
)


# 这些是确定性 P0 规则，不依赖外部模型，也不接受用户注入任意正则。
BUILTIN_RULES: tuple[BuiltinRule, ...] = (
    BuiltinRule(
        id="builtin:cn_mobile",
        label="phone",
        display_label="手机号",
        pattern=r"(?<![0-9])(?:(?:\+|00)86[-\s]?)?1[3-9][0-9](?:[-\s]?[0-9]{4}){2}(?![0-9])",
        priority=70,
        confidence=0.96,
        validator="cn_mobile",
    ),
    BuiltinRule(
        id="builtin:cn_id_card",
        label="id_card",
        display_label="身份证号",
        pattern=r"(?<![0-9A-Za-z])[1-9][0-9]{5}(?:18|19|20)[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])[0-9]{3}[0-9Xx](?![0-9A-Za-z])",
        priority=100,
        confidence=0.99,
        validator="cn_id",
    ),
    BuiltinRule(
        id="builtin:email",
        label="email",
        display_label="邮箱",
        pattern=r"(?<![A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}(?![A-Za-z0-9\-])",
        priority=90,
        confidence=0.98,
        validator="email",
    ),
    BuiltinRule(
        id="builtin:bank_card",
        label="bank_card",
        display_label="银行卡号",
        pattern=r"(?<![0-9])(?:[0-9][ -]?){15,18}[0-9](?![0-9])",
        priority=85,
        confidence=0.95,
        validator="bank_luhn",
    ),
    BuiltinRule(
        id="builtin:amount",
        label="amount",
        display_label="金额",
        pattern=AMOUNT_PATTERN,
        priority=88,
        confidence=0.97,
        validator="amount",
    ),
)

# M1 扩展候选组：由项目规则显式启用，避免对原有只认四类规则的项目造成命中漂移。
EXTENDED_BUILTIN_RULES: tuple[BuiltinRule, ...] = (
    BuiltinRule("builtin:cn_landline", "landline", "固定电话", r"(?<![0-9])0[1-9]{2,3}[- ]?[0-9]{7,8}(?![0-9])", 65, 0.93, "cn_landline"),
    BuiltinRule("builtin:cn_passport", "passport", "护照号", r"(?<![A-Za-z0-9])[EeGg][0-9]{8}(?![A-Za-z0-9])", 92, 0.94, "cn_passport"),
    BuiltinRule("builtin:cn_plate", "license_plate", "车牌号", r"(?<![A-Za-z0-9\u4e00-\u9fff])[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼][A-Z][A-HJ-NP-Z0-9]{5,6}(?![A-Za-z0-9])", 88, 0.94, "cn_plate"),
    BuiltinRule("builtin:vin", "vin", "车辆识别代号", r"(?<![A-HJ-NPR-Z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-HJ-NPR-Z0-9])", 86, 0.92, "vin"),
    BuiltinRule("builtin:ipv4", "ipv4", "IPv4 地址", r"(?<![0-9.])(?:25[0-5]|2[0-4][0-9]|1?[0-9]{1,2})(?:\.(?:25[0-5]|2[0-4][0-9]|1?[0-9]{1,2})){3}(?![0-9.])", 84, 0.96, "ipv4"),
    BuiltinRule("builtin:mac", "mac", "MAC 地址", r"(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])", 84, 0.96, "mac"),
    BuiltinRule("builtin:credit_code", "credit_code", "统一社会信用代码", r"(?<![0-9A-Z])91[0-9A-HJ-NPQRTUWXY]{16}(?![0-9A-Z])", 98, 0.96, "credit_code"),
    BuiltinRule("builtin:url", "url", "网址", r"(?<![A-Za-z0-9])(?:https?://|ftp://|www\.)[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+(?<![.,;:!?)\]])", 82, 0.94, "url"),
    BuiltinRule("builtin:ipv6", "ipv6", "IPv6 地址", r"(?<![0-9A-Fa-f:.])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?:\.[0-9]{1,3}){0,3}(?:%[0-9A-Za-z]+)?(?![0-9A-Fa-f:]|\.(?=[0-9]))", 84, 0.95, "ipv6"),
)


def display_label_for(label: str) -> str:
    return LABEL_DISPLAY.get(label, label or "手动标注")


RULE_CATEGORIES: dict[str, str] = {
    "general": "通用自定义",
    "personal_info": "个人基本信息",
    "financial_info": "财务审计",
    "technical_info": "IT 审计",
    "project_info": "项目工程",
    "organization_info": "组织信息",
    "vehicle_info": "车辆信息",
}

# 仅用于规则目录展示、筛选与诊断，不改变既有检测逻辑。
BUILTIN_RULE_INFO: dict[str, dict[str, str]] = {
    "builtin:cn_mobile": {"category": "personal_info", "description": "中国大陆 11 位手机号，可带 +86 / 0086 前缀与空格、连字符分隔。", "sample": "138 0013 8000"},
    "builtin:cn_id_card": {"category": "personal_info", "description": "18 位居民身份证格式，并校验出生日期与末位校验码。", "sample": "11010519491231002X"},
    "builtin:email": {"category": "personal_info", "description": "常见邮箱地址格式，匹配完整本地部分、域名与顶级域。", "sample": "zhangsan@example.test"},
    "builtin:bank_card": {"category": "financial_info", "description": "16–19 位数字卡号，允许空格或连字符分组，并通过 Luhn 校验。", "sample": "6222 0212 3456 7890 3"},
    "builtin:amount": {"category": "financial_info", "description": "带明确货币单位或币种标记的金额，支持千分位、小数、正负号与「万 / 亿 / 元」等常见写法；默认启用。", "sample": "人民币 1,234.56 万元"},
    "builtin:cn_landline": {"category": "personal_info", "description": "带区号的固定电话线索，需启用扩展规则。", "sample": "010-12345678"},
    "builtin:cn_passport": {"category": "personal_info", "description": "普通护照号码格式线索，需启用扩展规则并人工复核。", "sample": "E12345678"},
    "builtin:cn_plate": {"category": "vehicle_info", "description": "中国大陆燃油与新能源车牌号线索，需启用扩展规则。", "sample": "京A12345"},
    "builtin:vin": {"category": "vehicle_info", "description": "17 位车辆识别代号，排除易混字符，需启用扩展规则。", "sample": "LHGCM82633A004352"},
    "builtin:ipv4": {"category": "technical_info", "description": "IPv4 网络地址，需启用扩展规则。", "sample": "192.0.2.10"},
    "builtin:mac": {"category": "technical_info", "description": "冒号或连字符分隔的 MAC 地址，需启用扩展规则。", "sample": "00:1A:2B:3C:4D:5E"},
    "builtin:credit_code": {"category": "organization_info", "description": "统一社会信用代码，带字符集与校验位验证，需启用扩展规则。", "sample": "91350100M000100Y43"},
    "builtin:url": {"category": "technical_info", "description": "HTTP / HTTPS / FTP / www 开头的网址线索，需启用扩展规则。", "sample": "https://example.test/path"},
    "builtin:ipv6": {"category": "technical_info", "description": "IPv6 网络地址，需启用扩展规则。", "sample": "2001:db8::1"},
}


def all_builtin_rules() -> tuple[BuiltinRule, ...]:
    return BUILTIN_RULES + EXTENDED_BUILTIN_RULES


def builtin_rule_catalog(rules: dict | None = None) -> list[dict]:
    """返回内置规则目录及当前启用状态，供规则管理界面与诊断使用。"""
    active = rules or {}
    disabled = set(active.get("disabled_builtin") or [])
    extended_on = bool(active.get("extended"))
    rows: list[dict] = []
    for group_rules, group in ((BUILTIN_RULES, "base"), (EXTENDED_BUILTIN_RULES, "extended")):
        for rule in group_rules:
            info = BUILTIN_RULE_INFO.get(rule.id, {})
            enabled = rule.id not in disabled and (group == "base" or extended_on)
            rows.append({
                "id": rule.id,
                "label": rule.label,
                "displayLabel": rule.display_label,
                "group": group,
                "category": info.get("category", "general"),
                "description": info.get("description", ""),
                "sample": info.get("sample", ""),
                "priority": rule.priority,
                "confidence": rule.confidence,
                "validator": rule.validator,
                "enabled": enabled,
                "disabled": rule.id in disabled,
            })
    return rows
