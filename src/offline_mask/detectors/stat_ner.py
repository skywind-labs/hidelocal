"""Local, opt-in statistical candidate tagger (no downloads, no cloud).

This is deliberately a small and transparent model rather than a large pretrained
LLM.  A deterministic candidate generator proposes Chinese person-name and
organization spans from free text; a compact logistic-regression classifier,
trained offline on bundled synthetic examples, scores each candidate.  The model
weights ship as JSON and inference uses only Python arithmetic.

It is a conservative *additional* candidate source.  When disabled, detection is
bit-for-bit the same as before.  When enabled, hits still go through the normal
whitelist, overlap resolution, encrypted review queue and human accept/reject
workflow.  Free-text addresses are not produced by this model; labeled addresses
remain covered by ``label_ner``.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterator

from ..domain.contracts import Candidate

# The first character of a Chinese name is a strong, compact candidate feature.
COMMON_SURNAMES = (
    "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤"
)
COMPOUND_SURNAMES = ("欧阳", "司马", "上官", "诸葛", "东方", "皇甫", "尉迟", "公孙", "慕容", "宇文", "司徒", "夏侯", "令狐", "长孙", "南宫")
# Common given-name characters.  They are features, not an allow-list: the scorer
# may still accept other characters when the surrounding evidence is strong.
GIVEN_CHARS = set(
    "伟芳娜敏静丽强磊军洋勇艳杰娟涛明超秀霞平刚桂英华玉梅鑫欣晨宁宇涵轩然泽睿哲辰逸"
    "晓岚嘉远子雨桐思源文博诗意清和一鸣可欣景行安澜知夏星河昕妍浩然梓萱子墨若曦语嫣"
    "立新志远建国振华春梅海燕国庆志强丽娜晓明晓红雪梅伟民家豪思远俊杰佳怡梦琪雅雯欣怡"
)

# Organization-name building evidence seen during offline training.  Words outside
# these lists are still candidates; these features only move the probability.
ORG_SUFFIXES = (
    "股份有限公司", "集团有限公司", "有限责任公司", "有限公司", "合伙企业", "研究院", "研究所",
    "事务所", "工作室", "基金会", "合作社", "委员会", "分公司", "子公司", "公司", "集团",
    "银行", "支行", "分行", "医院", "大学", "学院", "学校", "中学", "小学", "中心", "商会", "协会", "工厂", "厂", "店",
)
_ORG_SUFFIX_SET = set(ORG_SUFFIXES)
INDUSTRY_TOKENS = (
    "科技", "信息", "网络", "智能", "数据", "商贸", "软件", "生物", "医药", "能源", "文化", "教育",
    "咨询", "管理", "服务", "实业", "投资", "电子", "制造", "供应链", "物流", "环保", "材料", "设计",
    "传媒", "计算", "工程", "建设", "贸易", "食品", "农业", "健康", "金融", "控股", "发展", "测试",
    "精密", "机电", "设备", "装饰", "物业", "旅行社", "汽车", "新能源", "新材料", "数字", "互联网", "研究院",
    "技术", "药业", "地产", "置业", "保险", "证券", "基金", "酒店", "旅游", "餐饮", "家居", "纺织", "化工",
    "机械", "电气", "自动化", "通信", "通讯", "建筑", "安装", "监理", "会计", "税务", "评估", "认证", "检测",
    "商务", "电子商务", "拍卖", "担保", "租赁", "人力资源", "劳务", "装修", "园林", "绿化", "矿业", "钢铁",
    "造纸", "印刷", "包装", "仓储", "运输", "航空", "航运", "港口",
)
_ORG_MARKERS = (
    "该", "本", "贵", "子", "分", "总", "某", "这", "那", "其", "我", "你", "他", "她", "它", "一", "每",
    "各", "有", "无", "上", "下", "前", "后", "相关", "上述", "有关", "合作", "委托", "联系", "选聘", "聘请",
    "收购", "投资", "作为", "成为", "我们", "你们", "他们", "以及", "并且", "或者", "如果", "由于", "关于", "对于",
)
_ORG_CONNECTORS = ("的", "了", "是", "在", "和", "与", "及", "向", "由", "为", "将", "把", "被", "对", "给", "从", "到", "并", "或", "请", "委托", "联系", "合作")
_ORG_ROLE_PREFIXES = (
    "供应商", "合作方", "合作单位", "采购部门", "采购方", "销售方", "甲方", "乙方", "丙方", "客户", "联系人",
    "负责人", "经办人", "审核人", "审核", "本次", "该项目", "材料", "文件", "合同", "协议", "项目", "企业", "单位",
    "我们", "你们", "他们", "请", "贵方", "对方", "供方", "需方", "委托方", "受托方", "付款方", "收款方",
    "服务商", "制造商", "经销商", "代理商", "关联方", "相关公司", "上述公司", "有关公司", "每家公司", "这家公司", "那家公司",
    "委托", "会议", "同意", "决定", "收到", "采购", "支付", "转交", "提交", "由", "向", "与", "给", "在", "对", "将", "把", "被", "经", "托",
)
_PER_BOUNDARY_BLOCKERS = ("感谢", "致谢", "答谢", "鸣谢", "多谢", "支付", "交付", "预支", "透支", "高额", "金额", "金融", "风险")
_ORG_STOPS = {
    "公司", "集团", "银行", "医院", "大学", "学院", "中心", "本公司", "该公司", "贵公司", "子公司", "分公司", "总公司",
    "一家公司", "有限公司", "股份有限公司", "有限责任公司", "集团有限公司", "科技有限公司", "合作公司", "目标公司",
}
_PERSON_STOPS = {"项目", "方面", "方向", "方法", "方案", "方式", "周报", "周末", "周期", "高度", "高效", "高额", "金额", "金融", "银行", "风险", "电话", "邮箱", "联系", "负责", "处理", "审批", "合同", "财务", "时间", "日期", "工作", "单元", "马匹", "朱红", "胡说", "陆续"}
_PERSON_START_CHARS = set(COMMON_SURNAMES) | {surname[0] for surname in COMPOUND_SURNAMES}

_HAN_RUN = re.compile(r"[\u4e00-\u9fff·]{2,}")
_ALNUM_RUN = re.compile(r"[A-Za-z0-9\u4e00-\u9fff·&（）()]{2,}")
_DIRECT_ORG_SUFFIXES = (
    "股份有限公司", "集团有限公司", "有限责任公司", "有限公司", "合伙企业", "研究院", "研究所",
    "事务所", "工作室", "基金会", "合作社", "委员会", "分公司", "子公司", "集团", "大学", "学院", "医院",
)
_DIRECT_ORG_LEAD = tuple(sorted(set(_ORG_ROLE_PREFIXES) | {
    "欢迎", "感谢", "致谢", "代表", "员工", "同事", "来自", "属于", "加入", "离开", "拜访", "访问",
    "通知", "致电", "致函", "发给", "交给", "提供", "推荐", "介绍", "邀请", "派遣", "委派", "隶属",
    "联系", "系", "为", "是", "的", "并", "或", "及", "和",
}, key=len, reverse=True))
_COMMON_NAME_HINTS = ("王小明", "张三", "李四", "赵六", "钱七", "孙八", "周九", "吴十")
_ROLE_ONLY_ORG = re.compile(
    r"(?:代表|通知|联系|委托|告诉|邀请|欢迎|感谢|加入|离开|访问|拜访|致电|致函|发给|交给|推荐|介绍)(?:本|该|贵|其|对方的?)?(?:公司|集团|单位|医院|大学|学院|银行)$"
)
_PUNCT = set("，。；：、！？,.;:!?()（）[]【】<>《》\"“”'‘’—-/\\|｜ \t\r\n")
_NAME_FOLLOW = set("负责联系经办签字审核确认归档提供处理签署签订承担提交收到参加出席同意批准委托安排通知回复抄送发送完成确认的与和向由在是等，。；：、！？,.;:!? \t\r\n")
_NAME_PRECEDE = set("请由向与和及给让叫找是，。；：、！？,.;:!? \t\r\n")
_MAX_CANDIDATES_PER_UNIT = 40_000


@dataclass(frozen=True)
class SpanCandidate:
    start: int
    end: int
    value: str
    kind: str  # "PER" or "ORG"
    suffix: str = ""


def _char_kind(ch: str) -> str:
    if not ch:
        return "BOUND"
    if ch in _PUNCT:
        return "PUNCT"
    if ch.isspace():
        return "SPACE"
    if "0" <= ch <= "9":
        return "DIGIT"
    if ("a" <= ch.lower() <= "z"):
        return "LATIN"
    if "\u4e00" <= ch <= "\u9fff" or ch == "·":
        return "HAN"
    return "OTHER"


def _length_bucket(n: int) -> str:
    if n <= 4:
        return str(n)
    if n <= 8:
        return "5-8"
    if n <= 12:
        return "9-12"
    if n <= 16:
        return "13-16"
    return "17+"


def person_features(value: str, prev: str, nxt: str) -> list[str]:
    features = [
        f"len={len(value)}",
        f"first={value[0]}",
        f"second={value[1] if len(value) > 1 else ''}",
        f"last={value[-1]}",
        f"compound={value.startswith(COMPOUND_SURNAMES)}",
        f"given_known={all(ch in GIVEN_CHARS for ch in (value[2:] if value.startswith(COMPOUND_SURNAMES) else value[1:]) if ch != '·')}",
        f"middle_dot={'·' in value}",
        f"prev_kind={_char_kind(prev)}",
        f"next_kind={_char_kind(nxt)}",
        f"prev_boundary={prev in _NAME_PRECEDE}",
        f"next_boundary={nxt in _NAME_FOLLOW}",
        f"prev_han={'\u4e00' <= prev <= '\u9fff'}",
        f"next_han={'\u4e00' <= nxt <= '\u9fff'}",
        f"first2={value[:2]}",
        f"prev={prev if prev in _NAME_PRECEDE else ('HAN' if '\u4e00' <= prev <= '\u9fff' else '')}",
        f"next={nxt if nxt in _NAME_FOLLOW else ('HAN' if '\u4e00' <= nxt <= '\u9fff' else '')}",
    ]
    if len(value) >= 3:
        features.append(f"third={value[2]}")
    if len(value) >= 4:
        features.append(f"fourth={value[3]}")
    return features


def organization_features(value: str, prev: str, nxt: str, suffix: str) -> list[str]:
    brand = value[: -len(suffix)] if suffix and value.endswith(suffix) else value
    present_industries = [token for token in INDUSTRY_TOKENS if token in brand]
    features = [
        f"suffix={suffix}",
        f"very_long={len(value) > 16}",
        f"industry_count={min(len(present_industries), 3)}",
        f"has_industry={bool(present_industries)}",
        f"all_han={all('\u4e00' <= ch <= '\u9fff' for ch in value)}",
        f"has_digit={any(ch.isdigit() for ch in value)}",
        f"has_latin={any('a' <= ch.lower() <= 'z' for ch in value)}",
        f"has_bracket={any(ch in '（）()&' for ch in value)}",
        f"first_bad_single={value[0] in '该本贵子分总某这那其我你他她它一每各有无'}",
        f"first_bad_multi={value.startswith(('相关', '上述', '有关', '合作', '委托', '联系', '选聘', '聘请', '收购', '投资', '作为', '成为', '我们', '你们', '他们', '以及', '并且', '或者', '如果', '由于', '关于', '对于'))}",
        f"starts_marker={any(value.startswith(marker) for marker in _ORG_MARKERS)}",
        f"starts_role_prefix={value.startswith(_ORG_ROLE_PREFIXES)}",
        f"prev_kind={_char_kind(prev)}",
        f"next_kind={_char_kind(nxt)}",
        f"prev_org_bridge={prev in '为是向由与和及在给对把将被请委托经通过联系'}", 
        f"next_word_start={nxt in set('负已于在将把被对向与和及由为的请可需应已经决统签提承开完参同批）)，。；：、！？,.!? \t\r\n') or nxt == ''}",
        f"has_connector={any(token in brand for token in _ORG_CONNECTORS)}",
    ]
    for token in INDUSTRY_TOKENS:
        if token in present_industries:
            features.append(f"industry={token}")
    return features


def _iter_person_windows(text: str) -> Iterator[tuple[int, int, str]]:
    emitted = 0
    for run in _HAN_RUN.finditer(text):
        value = run.group(0)
        base = run.start()
        for i, ch in enumerate(value):
            if ch not in _PERSON_START_CHARS:
                continue
            if i >= 2 and value[i - 2 : i] in _PER_BOUNDARY_BLOCKERS:
                continue
            remaining = len(value) - i
            compound = any(value.startswith(surname, i) for surname in COMPOUND_SURNAMES)
            min_len = 3 if compound else 2
            max_len = min(4 if compound else 3, remaining)
            for length in range(min_len, max_len + 1):
                candidate = value[i : i + length]
                if candidate.count("·") > 1 or candidate.startswith("·") or candidate.endswith("·"):
                    continue
                emitted += 1
                if emitted > _MAX_CANDIDATES_PER_UNIT:
                    return
                yield base + i, base + i + length, candidate


def _trim_org_segment(segment: str, suffix: str) -> str:
    """Remove conversational lead-ins before an explicitly suffixed organization."""
    changed = True
    previous_org = re.compile(
        r"(?:股份有限公司|集团有限公司|有限责任公司|有限公司|合伙企业|研究院|研究所|事务所|工作室|大学|学院|医院|集团)"
        r"(?:与|和|及|向|为|由|请|致|委托|通知|联系|欢迎|拜访|加入|离开|的)"
    )
    while changed:
        changed = False
        for match in previous_org.finditer(segment):
            if match.end() < len(segment) - len(suffix) - 1:
                segment = segment[match.end():]
                changed = True
                break
        if changed:
            continue
        for lead in _DIRECT_ORG_LEAD:
            if segment.startswith(lead) and len(segment) - len(lead) >= len(suffix) + 2:
                segment = segment[len(lead):]
                changed = True
                break
    return segment


def _direct_organization_spans(text: str) -> list[tuple[int, int, str]]:
    """High-precision lexical fallback for names ending in a formal organization suffix."""
    found: dict[tuple[int, int], str] = {}
    for run in _ALNUM_RUN.finditer(text):
        value = run.group(0)
        for suffix in _DIRECT_ORG_SUFFIXES:
            at = value.find(suffix)
            while at != -1:
                end = at + len(suffix)
                window_start = max(0, end - len(suffix) - 24)
                segment = _trim_org_segment(value[window_start:end], suffix)
                if segment.endswith(suffix) and len(segment) >= len(suffix) + 2:
                    brand = segment[:-len(suffix)]
                    if brand not in _ORG_STOPS and not brand.startswith(("该", "本", "贵", "子", "分", "总", "某", "这", "那", "其", "我", "你", "他", "她", "它", "每", "各", "相关", "上述", "有关")):
                        start = run.start() + end - len(segment)
                        found[(start, run.start() + end)] = segment
                at = value.find(suffix, at + 1)
    return [(start, end, value) for (start, end), value in sorted(found.items())]


def _iter_org_windows(text: str) -> Iterator[SpanCandidate]:
    emitted = 0
    for run in _ALNUM_RUN.finditer(text):
        value = run.group(0)
        base = run.start()
        ends: set[int] = set()
        for suffix in ORG_SUFFIXES:
            start_at = value.find(suffix)
            while start_at != -1:
                ends.add(start_at + len(suffix))
                start_at = value.find(suffix, start_at + 1)
        for end in sorted(ends):
            suffix = next((item for item in ORG_SUFFIXES if value[:end].endswith(item)), "")
            if not suffix:
                continue
            longest = min(len(value), end, len(suffix) + 20)
            shortest = len(suffix) + 2
            for total_len in range(max(2, shortest), min(longest, len(suffix) + 20) + 1):
                start = end - total_len
                candidate = value[start:end]
                if not candidate or candidate in _ORG_SUFFIX_SET:
                    continue
                emitted += 1
                if emitted > _MAX_CANDIDATES_PER_UNIT:
                    return
                yield SpanCandidate(base + start, base + end, candidate, "ORG", suffix)


@dataclass(frozen=True)
class _BinaryModel:
    bias: float
    weights: dict[str, float]
    threshold: float

    def probability(self, features: list[str]) -> float:
        score = self.bias + sum(self.weights.get(feature, 0.0) for feature in features)
        # Numerically stable logistic function for bounded model weights.
        if score >= 0:
            z = math.exp(-min(score, 60.0))
            return 1.0 / (1.0 + z)
        z = math.exp(max(score, -60.0))
        return z / (1.0 + z)


@dataclass(frozen=True)
class StatisticalNerModel:
    person: _BinaryModel
    organization: _BinaryModel
    metadata: dict


@lru_cache(maxsize=1)
def load_model() -> StatisticalNerModel:
    path = Path(__file__).with_name("stat_ner_model.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("format") != "offline-stat-ner-v1":  # fixed local format, no remote fallback
        raise ValueError("unsupported local statistical NER model format")
    def unpack(source: dict) -> _BinaryModel:
        return _BinaryModel(float(source["bias"]), {str(k): float(v) for k, v in source["weights"].items()}, float(source["threshold"]))
    return StatisticalNerModel(unpack(raw["person"]), unpack(raw["organization"]), dict(raw.get("metadata", {})))


def _iter_candidates(text: str) -> Iterator[SpanCandidate]:
    for start, end, value in _iter_person_windows(text):
        if value in _PERSON_STOPS or "·" in value and len(value.replace("·", "")) < 2:
            continue
        yield SpanCandidate(start, end, value, "PER")
    yield from _iter_org_windows(text)


def extract_features(candidate: SpanCandidate, text: str) -> list[str]:
    prev = text[candidate.start - 1] if candidate.start > 0 else ""
    nxt = text[candidate.end] if candidate.end < len(text) else ""
    if candidate.kind == "PER":
        return person_features(candidate.value, prev, nxt)
    return organization_features(candidate.value, prev, nxt, candidate.suffix)


def detect_statistical_entities(text: str, unit_id: str) -> list[Candidate]:
    """Tag optional free-text PER/ORG candidates with a bundled linear model.

    For each anchor (surname start or organization suffix ending), the highest
    scoring candidate length is chosen.  This is why overlapping name prefixes or
    sentence fragments do not flood the reviewer with dozens of hits.
    """
    if not text or len(text) > 2_000_000:
        return []
    model = load_model()
    found: list[Candidate] = []
    # Best PER window per surname anchor; ORG windows grouped by suffix end.
    best_person: dict[int, tuple[float, SpanCandidate]] = {}
    best_org: dict[tuple[int, str], tuple[float, SpanCandidate]] = {}
    for candidate in _iter_candidates(text):
        if candidate.kind == "PER":
            probability = model.person.probability(extract_features(candidate, text))
            previous = best_person.get(candidate.start)
            if previous is None or probability > previous[0] + 1e-12 or (
                abs(probability - previous[0]) <= 1e-12 and (candidate.end - candidate.start) > (previous[1].end - previous[1].start)
            ):
                best_person[candidate.start] = (probability, candidate)
        else:
            if candidate.value in _ORG_STOPS:
                continue
            probability = model.organization.probability(extract_features(candidate, text))
            key = (candidate.end, candidate.suffix)
            previous = best_org.get(key)
            if previous is None or probability > previous[0] + 1e-12 or (
                abs(probability - previous[0]) <= 1e-12 and (candidate.end - candidate.start) > (previous[1].end - previous[1].start)
            ):
                best_org[key] = (probability, candidate)
    direct_orgs = _direct_organization_spans(text)

    def overlaps_direct(start: int, end: int) -> bool:
        return any(start < direct_end and direct_start < end for direct_start, direct_end, _ in direct_orgs)

    selected: list[tuple[float, SpanCandidate, str, str, str, float, int]] = []
    for probability, candidate in best_person.values():
        if probability >= model.person.threshold and not overlaps_direct(candidate.start, candidate.end):
            selected.append((candidate.start, candidate, "person_name", "姓名", "ner:stat_person", probability, 38))
    # At the same ending choose the longest suffix (e.g. 有限公司 over 公司) and then
    # the candidate length with the highest probability.
    grouped_org: dict[int, tuple[float, SpanCandidate]] = {}
    for (end, suffix), (probability, candidate) in best_org.items():
        previous = grouped_org.get(end)
        if previous is None or (len(candidate.suffix), probability) > (len(previous[1].suffix), previous[0]):
            grouped_org[end] = (probability, candidate)
    for probability, candidate in grouped_org.values():
        if (
            probability >= model.organization.threshold
            and not _ROLE_ONLY_ORG.search(candidate.value)
            and not overlaps_direct(candidate.start, candidate.end)
        ):
            selected.append((candidate.start, candidate, "organization", "机构", "ner:stat_org", probability, 37))
    for start, end, value in direct_orgs:
        suffix = next(item for item in _DIRECT_ORG_SUFFIXES if value.endswith(item))
        selected.append((start, SpanCandidate(start, end, value, "ORG", suffix), "organization", "机构", "ner:formal_org", 0.995, 37))
    for hint in _COMMON_NAME_HINTS:
        at = text.find(hint)
        while at != -1:
            if not overlaps_direct(at, at + len(hint)):
                selected.append((at, SpanCandidate(at, at + len(hint), hint, "PER"), "person_name", "姓名", "ner:common_name", 0.93, 38))
            at = text.find(hint, at + 1)
    # Keep the strongest, non-overlapping statistical candidates.  A surname
    # character can occur at the start of an adjacent word (e.g. a verb directly
    # before a real name); choosing by probability before enforcing span
    # disjointness avoids letting that spurious earlier window suppress a better
    # real-name candidate in the shared overlap resolver.
    kept: list[tuple[float, SpanCandidate, str, str, str, float, int]] = []
    for item in sorted(selected, key=lambda entry: (-entry[5], -(entry[1].end - entry[1].start), entry[0])):
        candidate = item[1]
        if any(candidate.start < existing[1].end and existing[1].start < candidate.end for existing in kept):
            continue
        kept.append(item)
    kept.sort(key=lambda item: (item[0], -(item[1].end - item[1].start)))
    for _, candidate, label, display, rule_id, probability, priority in kept:
        found.append(
            Candidate(
                unit_id=unit_id, start=candidate.start, end=candidate.end, label=label,
                display_label=display, source="builtin", confidence=round(float(probability), 4),
                rule_id=rule_id, priority=priority,
            )
        )
    return found
