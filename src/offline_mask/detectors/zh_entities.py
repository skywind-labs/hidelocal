"""Offline Chinese contextual entity recognizers (V2).

Conservative, explainable candidates: an appointment verb or title supplies the
person evidence; a named prefix plus an organization suffix supplies the
organization evidence; a department prefix + title gives the full job title and
a nested department evidence. Bare common nouns are deliberately not entities.
All vocabulary comes from ``config/zh_entities.json`` (with a small fallback
for wheel installs); projects can additionally use rule DSL keywords/rules.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..domain.contracts import Candidate

_FALLBACK: dict[str, Any] = {
    "job_titles": ["董事长", "总经理", "副总经理", "项目经理", "财务总监", "部长", "主任", "经理", "总监", "负责人"],
    "department_suffixes": ["事业部", "办公室", "财务部", "市场部", "技术部", "人力资源部", "信息中心", "部", "处", "科", "室"],
    "organization_suffixes": ["股份有限公司", "有限责任公司", "有限公司", "集团", "公司", "大学", "学院", "医院", "研究院", "政府", "协会", "银行"],
    "project_suffixes": ["建设项目", "工程项目", "改造项目", "研发项目", "项目"],
    "person_stop_words": ["本项目", "项目组", "负责人", "责任人", "部门经理", "项目经理"],
    "surnames": list("赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜谢邹喻柏章苏潘葛范彭郎鲁韦昌马苗方俞任袁柳鲍史唐薛雷贺倪汤罗毕郝邬安常于傅齐康伍余元顾孟平黄萧尹姚邵汪毛米戴谈宋庞熊舒杜阮蓝闵席季麻强贾路江童颜郭梅盛林钟徐邱骆高夏蔡田樊胡凌霍万柯卢莫房裘缪解应宗丁邓洪包石崔吉龚程邢裴陆荣翁荀惠曲封芮储靳段富焦巴侯全班秋仲伊仇甘厉武刘景詹龙叶幸黎白蒲赖卓屠池乔闻党翟谭劳姬申冉雍桑桂牛寿边燕冀浦尚温庄晏柴阎充慕连茹艾容向古易廖终居衡步都耿满弘匡国文寇广东利蔚越师巩聂晁冷辛简饶曾沙养鞠丰关查荆游权盖公欧阳上官司马东方独孤诸葛皇甫尉迟公孙慕容宇文司徒"),
}


@lru_cache(maxsize=1)
def _config() -> dict[str, Any]:
    # src/offline_mask/detectors/zh_entities.py -> repository root/config
    path = Path(__file__).resolve().parents[3] / "config" / "zh_entities.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _FALLBACK
    result = dict(_FALLBACK)
    for key in _FALLBACK:
        if isinstance(data.get(key), list) and all(isinstance(x, str) and x for x in data[key]):
            result[key] = list(dict.fromkeys(data[key]))
    return result


def clear_config_cache() -> None:
    _config.cache_clear()


_PUNCT = "。！？!?；;\n"
_STRONG_LEADS = (
    "被任命为", "副总经理", "首席执行官", "委员会办公室", "成立于", "总部位于", "隶属于", "担任", "出任", "负责", "承担", "参与", "主导", "牵头", "推进", "中标", "承建", "启动", "签订", "签署", "完成", "开展", "对接", "加入", "联系", "来自", "邀请", "聘请", "任命", "关于", "有关", "涉及", "供应商为", "供应商是", "合作单位为", "合作单位是", "合作方为", "合作方是", "客户为", "客户是", "甲方为", "甲方是", "乙方为", "乙方是", "委托方为", "委托方是", "采购单位为", "采购单位是", "中标方为", "中标方是", "服务方为", "服务方是", "收款方为", "收款方是", "就职于", "任职于", "属于", "包括", "例如", "比如", "旗下", "下属",
)
_WEAK_LEADS = ("为", "是", "有", "在", "于", "的", "了", "由", "向", "与", "和", "及", "到", "从", "将", "把", "被", "对", "都", "也", "请", "让", "给", "跟", "同", "其", "该", "本", "我", "贵")
_NAMING_LEADS = _STRONG_LEADS + ("任",)
# A leading two-character business verb may itself be part of a name
# (运营管理部 / 建设银行), so only these unambiguous leads may trim at offset 0.
_LEADING_SAFE_LEADS = {
    "负责", "承担", "参与", "主导", "牵头", "推进", "中标", "承建", "启动", "签订", "签署",
    "完成", "开展", "对接", "加入", "联系", "来自", "邀请", "聘请", "任命", "关于", "有关",
    "涉及", "包括", "例如", "比如", "旗下", "下属",
}
_GENERIC_ENTITY_STARTS = re.compile(r"^(?:本|该|此|其|各|某|任何|上述|相关|有关|这个|那个|一个|这家|那家|一家|本次|普通|一般)(?:单位|公司|集团|项目|工程|部门|机构)?$|^(?:本次|这次|上述|相关|有关|任何|一个|某个)")
_PERSON_BAD = re.compile(r"(?:公司|集团|部门|中心|项目|会议|制度|工作|管理|信息|安全|财务|建设|进度|负责|担任|出任|总经理|经理|总监|部长|主任|处长|科长|局长|主管|专员|助理|秘书|工程师|会计|老师|医生|主席|书记|委员|员工|人员|大家|我们|你们|他们|她们|同志|先生|女士|集团|有限|控股|技术|行政|人事|市场|销售|采购|生产|运营|质量|服务|客户|产品|工会|党委|政府|学校|医院|研究院|委员会|办公室|需要|应当|必须|按时|加强|要求|讨论|计划|报告|通知|合同|文件|附件|表格|情况|问题|结果|原因|办法|方式|时间|地点|内容|数据|系统|平台|业务|流程|标准|规范|制度|建设|进度|计划|年度|下一年度|总结|分析|方案|措施|意见|建议|目标|任务|职责|权限|记录|清单|台账|情况|金额|费用|预算|资金|账户|号码|电话|地址|日期|编号|代码|名称|类型|状态|备注|说明|示例|样例|虚构|测试)$")
_VERB_APPOINT = re.compile(r"被任命为|被聘为|当选为|出任|升任|调任|继任|兼任|聘为|担任|任职于|任职|任|是")
_AFTER_VERB = re.compile(r"负责|承担|主导|牵头|主持|分管|管理|完成|推进|参与|组织|带领|出任|担任|任|是")
_BOUNDARY_AFTER_NAME = ("出席", "参加", "主持", "负责", "担任", "提出", "表示", "指出", "认为", "强调", "签署", "签订", "发言", "讲话", "同志", "先生", "女士", "老师", "医生", "教授", "团队", "带领", "分管", "牵头", "主导", "推进", "完成", "提交", "将", "在", "与", "及", "和", "等", "已", "于", "向", "对")
_GENERIC_NAMES = {"公司", "集团", "我们", "你们", "他们", "大家", "各位", "全体", "员工", "职工", "人员", "领导", "同事", "客户", "甲方", "乙方", "有关", "相关", "上述", "本次", "会议", "制度", "工作", "管理", "信息", "安全", "财务", "项目", "建设", "经理", "总监", "部长", "主任", "处长", "科长", "主管", "负责", "责任", "任务", "任何", "时间", "地点", "需要", "应当", "必须", "可以", "一个", "部分", "内部", "外部", "合作", "出席", "参加", "要求", "制度", "流程"}
_TITLE_FOLLOW_BAD = ("部门", "人员", "层级", "人数", "队伍", "岗位", "职责", "制度", "工作", "会议", "要求", "办公室")
# Exact department-looking words that are ordinary nouns rather than a named unit.
_DEPT_BAD = {"内部", "外部", "全部", "部分", "局部", "干部", "部门", "总部", "分部", "支部", "北部", "南部", "东部", "西部", "中部", "底部", "顶部", "头部", "尾部", "部队", "局部", "上级", "下级", "同级", "组织", "单位", "负责", "管理", "服务", "技术", "业务", "工作", "相关", "上述", "本次", "这个", "那个", "每个", "各个", "所有", "一些", "干部", "办事处", "门部", "有关", "相应"}
_DEPT_STEMS = {
    "财务", "人事", "综合", "业务", "管理", "研发", "技术", "行政", "市场",
    "销售", "采购", "质量", "安全", "工程", "生产", "办公", "组织", "宣传",
    "审计", "法务", "后勤", "信息", "项目", "运营", "设计", "品牌", "企划",
    "策划", "培训", "商务", "物流", "仓储", "计划", "客服", "风控", "合规",
    "战略", "投资", "招商", "渠道", "产品", "运营管理", "安全管理", "工程管理",
    "生产管理", "行政管理", "信息技术", "人力资源", "综合管理", "技术研发",
    "技术质量", "项目管理", "品质管理", "供应链",
}
_WEAK_ORG_SUFFIXES = {"工作室", "实验室", "创新中心", "产业联盟"}
_DEPT_RESPONSIBILITY = ("负责", "承担", "牵头", "主管", "管理", "组织", "开展", "审核", "审批", "提交", "执行", "落实", "制定", "发布")
_NAME_ADVERBS = ("分别", "共同", "一起", "同时", "亲自", "将", "已", "曾", "也", "还", "仍", "均", "都")
_DEPT_GENERIC_STANDALONE = {"办公室", "工会", "团委", "党总支", "党支部", "党委", "事业部", "工作部"}


def _matching(text: str, values: list[str]) -> str:
    return "|".join(re.escape(v) for v in sorted(set(values), key=len, reverse=True))


def _trim_left(value: str, end_in_value: int, strong: tuple[str, ...], weak: tuple[str, ...]) -> int:
    """Return a conservative local start after the last discourse/verb lead.

    Single-character particles are ambiguous inside proper names (华为, 协和).
    Only strip them at the start of the remaining fragment, or strip particles
    that are almost never part of a name (的/了/是). Longer grammatical leads
    such as 供应商为/旗下 are safe anywhere before the name.
    """
    prefix = value[:end_in_value]
    boundary = 0
    for token in strong:
        pos = prefix.rfind(token)
        if pos >= 0:
            if pos == 0 and len(token) < 3 and token not in _LEADING_SAFE_LEADS:
                continue
            # "信任科技有限公司" / "主任..." contain 任 inside a word, while 王芳任财务部
            # is an appointment verb. Ignore only the ambiguous single-character form
            # in common non-appointment compounds (the other role verbs are multi-char).
            if token == "任" and (pos == 0 or prefix[pos - 1:pos] in "责主信胜就历任现前兼出担"):
                continue
            boundary = max(boundary, pos + len(token))
    # Repeated leading conjunctions/prepositions: 与华信集团 / 为华为...
    lead = prefix[boundary:]
    ordered_weak = sorted(set(weak), key=len, reverse=True)
    consumed = 0
    while consumed < len(lead):
        token = next((item for item in ordered_weak if lead.startswith(item, consumed)), None)
        if token is None:
            break
        consumed += len(token)
    boundary += consumed
    # Internal 的/了/是 are safe grammatical boundaries; do not use 为/和/有 here,
    # because those characters are common inside organization names.
    tail = prefix[boundary:]
    for token in ("的", "了", "是", "由"):
        if token in weak:
            pos = tail.rfind(token, 1)
            if pos > 0:
                boundary += pos + len(token)
                tail = prefix[boundary:]
    return boundary


def _name_problem(name: str, stops: set[str]) -> bool:
    if name in stops or name in _GENERIC_NAMES or len(name) < 2 or len(name) > 4:
        return True
    if not re.fullmatch(r"[\u4e00-\u9fff]+", name):
        return True
    if _PERSON_BAD.search(name) or name.endswith(("组", "队", "会", "部", "处", "科", "室", "中心", "公司", "集团")):
        return True
    return False


def _extend_title(text: str, start: int, end: int, cfg: dict[str, Any]) -> tuple[int, str]:
    """Attach a preceding matched department to a role: 财务部 + 部长."""
    config_depts = cfg.get("department_suffixes", [])
    role = text[start:end]
    if len(role) > 2 and any(role.endswith(s) for s in config_depts if len(s) > 1):
        # The longest-title pass already consumed a compound such as 财务总监.
        return start, role
    return start, role


def detect_zh_entities(text: str, unit_id: str, config: dict[str, Any] | None = None) -> list[Candidate]:
    if not text:
        return []
    cfg = config or _config()
    found: list[Candidate] = []
    seen: set[tuple[int, int, str]] = set()
    job_spans: list[tuple[int, int, str, float]] = []
    dept_spans: list[tuple[int, int, str]] = []
    person_spans: list[tuple[int, int]] = []
    org_spans: list[tuple[int, int]] = []

    def emit(start: int, end: int, label: str, display: str, confidence: float, rule: str, level: str, priority: int) -> None:
        if start < 0 or end > len(text) or end <= start:
            return
        marker = (start, end, label)
        if marker in seen:
            return
        seen.add(marker)
        found.append(Candidate(unit_id=unit_id, start=start, end=end, label=label, display_label=display,
                               source="builtin", confidence=confidence, rule_id=rule, priority=priority,
                               confidence_level=level))

    def blocked_by_label(start: int) -> bool:
        return start > 0 and text[start - 1] in "：:"

    # ---------------------------------------------------------- departments
    dept_suffixes = [s for s in cfg["department_suffixes"] if s]
    dept_re = re.compile(r"[\u4e00-\u9fff]{0,12}?(?:" + _matching(text, dept_suffixes) + r")")
    for match in dept_re.finditer(text):
        raw = match.group()
        dropped_prefix = 0
        for title in sorted(cfg["job_titles"], key=len, reverse=True):
            remainder = raw[len(title):] if raw.startswith(title) else ""
            # Keep real units such as 总经理办公室/董事长办公室 intact. Only
            # drop a role prefix when a connector clearly follows it
            # (部长和审计部 -> 审计部).
            if remainder and remainder[0] in _WEAK_LEADS + ("、", "，", ",", " "):
                dropped_prefix += len(title)
                raw = raw[len(title):]
                break
        # "...财务部部长和审计部..." leaves a stray last character of the
        # role (长) before the conjunction when the regex resumes.
        if len(raw) > 2 and raw[1] in "和及与" and raw[0] not in "和及与":
            dropped_prefix += 2
            raw = raw[2:]
        # The single-character 部/处/科/室 catches ordinary words; require a
        # real name of at least two CJK characters and a known domain prefix.
        start_local = _trim_left(raw, len(raw), _NAMING_LEADS + ("公司", "集团", "医院", "学校", "大学", "研究院", "研究所", "政府"), _WEAK_LEADS)
        value = raw[start_local:]
        start = match.start() + dropped_prefix + start_local
        if len(value) < 2 or value in _DEPT_BAD or _GENERIC_ENTITY_STARTS.match(value) or blocked_by_label(start):
            continue
        if len(value) > 12 or _PERSON_BAD.fullmatch(value):
            continue
        matched_suffix = next((s for s in sorted(dept_suffixes, key=len, reverse=True) if value.endswith(s)), "")
        if len(matched_suffix) == 1:
            base = value[:-1]
            if base not in _DEPT_STEMS:
                continue
            # 科技/科学/科目/科研 are ordinary words, not a 科 department.
            if matched_suffix == "科" and match.end() < len(text) and text[match.end()] in "技学目研普":
                continue
        # Suffix matching is lazy. If a longer suffix starts inside `value`
        # (e.g. 财务部 vs 部), only record the outward span.
        if any(value.endswith(existing[2]) and len(existing[2]) > len(value) for existing in dept_spans):
            continue
        # A bare ordinary word ending in 室/处/科 is especially noisy.
        if value[-1:] in {"室", "处", "科"} and len(value) < 3:
            continue
        # 技术部门/业务部门 are descriptions of a kind of unit, not the unit name.
        if match.end() < len(text) and text[match.end()] in "门":
            continue
        if matched_suffix == "办公室":
            office_prefix = value[:-len(matched_suffix)]
            if any(verb in office_prefix for verb in ("发送", "提交", "送至", "交至", "前往", "回到", "走进", "到达")) or "至" in office_prefix:
                continue
        dept_spans.append((start, match.end(), value))

    # ------------------------------------------------------------- job titles
    titles = [t for t in cfg["job_titles"] if t]
    title_re = re.compile(_matching(text, titles))
    raw_jobs: list[tuple[int, int, str, bool]] = []
    for match in title_re.finditer(text):
        start, end = match.start(), match.end()
        if blocked_by_label(start):
            continue
        following = text[end:end + 4]
        if match.group() == "主管" and following.startswith(("部门", "单位", "机构", "人员")) or following.startswith(_TITLE_FOLLOW_BAD):
            continue
        if match.group() == "负责人" and text[max(0, start - 3):start].endswith(("相关", "各部门", "部门", "主要", "分管", "具体", "各位", "各自", "各")):
            continue
        if match.group() in {"董事", "监事", "理事"} and following.startswith("会"):
            continue
        # Keep the role word itself ("部长"/"主任"), leaving the adjacent
        # department ("财务部"/"信息中心") as its own non-overlapping hit.
        # The two are linked by evidence, never collapsed into one span.
        raw_jobs.append((start, end, match.group(), False))
    # Remove base role fragments that overlap a compound title.
    raw_jobs.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    for start, end, value, has_dept in raw_jobs:
        if any(start >= s and end <= e and (s != start or e != end) for s, e, _, _ in job_spans):
            continue
        if any(start < e and s < end for s, e, _, _ in job_spans):
            continue
        job_spans.append((start, end, value, 0.91 if has_dept else 0.72))

    # ----------------------------------------------------------- organizations
    org_suffixes = [s for s in cfg["organization_suffixes"] if s]
    org_re = re.compile(r"[A-Za-z0-9\u4e00-\u9fff]{2,26}?(?:" + _matching(text, org_suffixes) + r")")
    for match in org_re.finditer(text):
        raw = match.group()
        suffix = next(s for s in sorted(org_suffixes, key=len, reverse=True) if raw.endswith(s))
        title_prefix = ""
        for title in sorted(cfg["job_titles"], key=len, reverse=True):
            if raw.startswith(title) and len(raw) > len(title):
                title_prefix = title
                raw = raw[len(title):]
                break
        before_suffix = len(raw) - len(suffix)
        start_local = _trim_left(raw, before_suffix, _NAMING_LEADS, _WEAK_LEADS)
        # Once a lead ends in a department/company name, only keep the last name.
        for structural in ("有限公司", "有限责任公司", "股份有限公司", "集团有限公司", "公司", "集团", "医院", "学校", "大学", "研究院", "研究所", "政府"):
            pos = raw.rfind(structural, start_local, before_suffix)
            if pos >= 0:
                start_local = max(start_local, pos + len(structural))
        value = raw[start_local:]
        start = match.start() + len(title_prefix) + start_local
        if len(value) < len(suffix) + 2 or len(re.findall(r"[\u4e00-\u9fff]", value)) < 2 or blocked_by_label(start):
            continue
        if _GENERIC_ENTITY_STARTS.match(value) or value.startswith(("上述", "相关", "有关", "本次", "这个", "那个", "本", "该", "贵", "我", "全体", "所有", "各位", "大家", "员工", "我们", "你们", "他们", "公司", "集团")):
            continue
        # Bare generic carrier nouns are not an organization name.
        prefix = value[:-len(suffix)] if value.endswith(suffix) else value
        if prefix in {"有限", "责任", "股份", "集团", "分", "子", "总", "本", "该", "贵", "我", "某", "各", "相关", "有关", "上述", "这家", "那家", "一家", "一家大", "普通"}:
            continue
        if prefix.endswith(("的", "了", "是", "为", "在", "到", "与", "和", "及")) and len(prefix) <= 3:
            continue
        if len(prefix) <= 3 and re.match(r"^.[由向在于是为把将被让给到从与和及的了]", prefix):
            continue
        # Strip an appointment verb between a person and the carrier:
        # 张三任公司副总经理 -> "公司" is generic, not an organization name.
        prefix_text = raw[:before_suffix]
        for appointment in re.finditer("任", prefix_text):
            before = prefix_text[:appointment.start()]
            if 1 <= len(before) <= 2 and any(before.startswith(s) for s in sorted(cfg["surnames"], key=len, reverse=True) if len(s) <= len(before)):
                start_local = max(start_local, appointment.end())
        value = raw[start_local:]
        start = match.start() + start_local
        if len(value) < len(suffix) + 2:
            continue
        org_spans.append((start, match.end()))
        # A whole-cell studio/lab name is weak evidence: without an explicit
        # relation or sentence context it should not become an accepted hit.
        if suffix in _WEAK_ORG_SUFFIXES and value == text.strip():
            org_spans.pop()
            continue
        # V2 contextual labels are distinct from the opt-in statistical NER
        # labels.  Default contextual detection must not look as if the
        # legacy stat-ner plugin was silently enabled.
        emit(start, match.end(), "organization_mention", "机构", 0.87, "zh:organization_context", "high", 64)

    # --------------------------------------------------------------- projects
    project_suffixes = [s for s in cfg["project_suffixes"] if s]
    project_re = re.compile(r"[A-Za-z0-9\u4e00-\u9fff“”\"《》·_-]{2,38}?(?:" + _matching(text, project_suffixes) + r")")
    project_leads = _NAMING_LEADS + ("的", "了", "由", "承担", "承建", "运营", "实施", "建设", "推进", "开展", "完成", "启动", "获批", "落地", "推进", "负责")
    for match in project_re.finditer(text):
        raw = match.group()
        suffix = next(s for s in sorted(project_suffixes, key=len, reverse=True) if raw.endswith(s))
        before_suffix = len(raw) - len(suffix)
        start_local = _trim_left(raw, before_suffix, project_leads, _WEAK_LEADS)
        # Strip quoted delimiters from the candidate edge.
        while start_local < len(raw) and raw[start_local] in "《》“”\"'‘’":
            start_local += 1
        value = raw[start_local:].replace("《", "").replace("》", "")
        # "信息化建设一期工程" contains 建设 as part of the name. If trimming
        # a later verb lead would leave only a generic suffix, fall back to the
        # latest lead boundary that still leaves a distinctive name prefix.
        if start_local > 0 and len(value) < len(suffix) + 2:
            allowed_start = len(raw) - len(suffix) - 2
            ends = [0]
            for token in project_leads:
                pos = raw.rfind(token, 0, before_suffix)
                if pos >= 0 and pos + len(token) <= allowed_start:
                    ends.append(pos + len(token))
            start_local = max(ends)
            value = raw.replace("《", "").replace("》", "")
        start = match.start() + start_local
        end = match.end()
        if blocked_by_label(start):
            # 项目名称：东城数据治理项目 — a named project after an explicit
            # "project/contract name" label is the strongest document context.
            label_context = text[max(0, start - 12):start]
            if not any(word in label_context for word in ("项目名称", "工程名称", "项目名", "工程名")):
                continue
        if len(value) < len(suffix) + 2 or not re.search(r"[A-Za-z\u4e00-\u9fff]", value) or _GENERIC_ENTITY_STARTS.match(value):
            continue
        following_char = text[end:end + 1]
        # 项目：… / 所属项目：… are field captions, not a project proper name.
        if following_char in {"：", ":"}:
            continue
        if value.startswith(("本", "该", "此", "上述", "相关", "有关", "本次", "所属", "所述", "这个", "那个", "一个", "各项", "重点", "专项", "在", "于", "为", "是", "的", "了", "和", "及", "与", "或", "等", "对", "将", "把", "由", "负责", "建设", "实施", "推进", "工作", "管理")):
            continue
        if value in {"本项目", "该项目", "项目", "本次项目", "相关项目", "有关项目", "一个项目", "各个项目", "工作项目", "管理项目", "实施项目", "建设项目", "工程项目"}:
            continue
        # Plain "项目" followed by a noun/role means the word is not a project name.
        if suffix == "项目":
            following = text[end:end + 1]
            if following and following not in "由的将已启顺进中签开实建等成通获验经迎圆正，。；、：:）)】》\"” \t\r\n":
                continue
            prefix = value[:-2]
            if any(bad in prefix for bad in (
                "经理", "负责", "需要", "应当", "提交", "进度", "本次", "按照", "制度",
                "建设过程", "加强", "讨论", "要求", "有关", "相关", "普通", "日常", "过程",
                "完成", "约定", "乙方", "甲方", "承建", "承担", "该公司", "公司负责",
            )):
                continue
            if len(prefix) < 2:
                continue
        if len(value) > 36 or len(value) < 4:
            continue
        # A project name must contain a distinctive prefix beyond a generic purpose.
        if value in {"重点项目", "重大项目", "试点项目", "示范项目", "建设项目", "工程项目"}:
            continue
        emit(start, end, "project_name_context", "项目", 0.87, "zh:project_context", "high", 63)

    # ----------------------------------------------------------------- people
    def add_person(start: int, end: int, confidence: float, rule: str, level: str) -> None:
        value = text[start:end]
        if _name_problem(value, set(cfg.get("person_stop_words", []))):
            return
        # Must start with a known surname (including compound surnames).
        if not any(value.startswith(s) for s in sorted(cfg["surnames"], key=len, reverse=True)):
            return
        # Entities/roles must never be relabelled as natural persons.
        if any(start < e and s < end for s, e in org_spans) or any(start < e and s < end for s, e, _ in dept_spans):
            return
        if any(start < e and s < end for s, e, _, _ in job_spans):
            return
        if any(existing == (start, end) for existing in person_spans):
            return
        if any(start < e and s < end for s, e in person_spans):
            return
        person_spans.append((start, end))
        emit(start, end, "person_mention", "姓名", confidence, rule, level, 68)

    def subject_end(verb_start: int) -> int:
        """Skip a shared adverb (分别/共同/将/已...) before an appointment verb."""
        end = verb_start
        changed = True
        while changed:
            changed = False
            for adverb in sorted(_NAME_ADVERBS, key=len, reverse=True):
                if end >= len(adverb) and text[end - len(adverb):end] == adverb:
                    end -= len(adverb)
                    changed = True
                    break
        return end

    def add_subject_list(end: int, confidence: float, rule: str, level: str) -> int:
        """Capture short proper-name lists such as 张伟、李娜分别担任…."""
        run_match = re.search(r"[\u4e00-\u9fff、]+$", text[:end])
        if not run_match:
            return 0
        run = run_match.group()
        if not re.search(r"[、和及与]", run):
            return 0
        offset = run_match.start()
        cursor = 0
        added = 0
        for part in re.split(r"([、和及与])", run):
            if part not in {"、", "和", "及", "与"} and 2 <= len(part) <= 4:
                start = offset + cursor
                before_count = len(person_spans)
                add_person(start, start + len(part), confidence, rule, level)
                added += len(person_spans) - before_count
            cursor += len(part)
        return added

    # Appointment verbs with a nearby recognized job title. Scan verbs rather
    # than lazy whole-run regexes, so leading discourse ("请张三担任") works.
    sentence_bounds = [m.start() for m in re.finditer(r"[。！？!?；;\n]", text)]
    for verb in _VERB_APPOINT.finditer(text):
        v = verb.group()
        pos = verb.start()
        if v == "任":
            before_ch = text[pos - 1:pos]
            after_ch = text[pos + 1:pos + 2]
            if before_ch in "责主历前现兼信胜就" or after_ch in "何务用性职命教意由免选期":
                # 任职 was matched by the longer alternative; these are 责任/任务 etc.
                if after_ch in "职务" or before_ch in "责主历前现信胜就":
                    continue
        # Remainder of this sentence, strictly after verb.
        stop = next((b for b in sentence_bounds if b > verb.end()), len(text))
        rest_end = min(stop, verb.end() + 28)
        nearby = [j for j in job_spans if verb.end() <= j[0] and j[1] <= rest_end]
        if not nearby:
            continue
        if not any(not any(ch in text[verb.end():j[0]] for ch in "，,") for j in nearby):
            continue
        # Characters immediately preceding the verb: try compound and normal names.
        prefix_end = subject_end(verb.start())
        if add_subject_list(prefix_end, 0.93, "zh:person_appointed", "high"):
            continue
        prefix_start = prefix_end
        while prefix_start > 0 and re.fullmatch(r"[\u4e00-\u9fff]", text[prefix_start - 1]) and prefix_end - prefix_start < 4:
            prefix_start -= 1
        chosen: tuple[int, int] | None = None
        for length in (4, 3, 2):
            s = prefix_end - length
            if s < 0:
                continue
            value = text[s:prefix_end]
            if _name_problem(value, set(cfg.get("person_stop_words", []))) or not any(value.startswith(x) for x in cfg["surnames"]):
                continue
            chosen = (s, prefix_end)
            break
        if chosen:
            add_person(chosen[0], chosen[1], 0.93, "zh:person_appointed", "high")

    # Name immediately after a title: 董事长王小明出席会议 / 业务部经理欧阳明远表示.
    for start, end, title, _ in job_spans:
        cursor = end
        for salutation in ("同志", "先生", "女士", "老师", "教授", "医生"):
            if text.startswith(salutation, cursor):
                cursor += len(salutation)
                break
        for length in (4, 3, 2):
            n_end = cursor + length
            if n_end > len(text):
                continue
            value = text[cursor:n_end]
            following = text[n_end:n_end + 4]
            boundary_ok = n_end >= len(text) or text[n_end] in "，,。；;：:、！？!? \t\r\n（(【[《“\"" or any(following.startswith(v) for v in _BOUNDARY_AFTER_NAME)
            if not boundary_ok:
                continue
            before_count = len(person_spans)
            add_person(cursor, n_end, 0.91, "zh:person_after_title", "high")
            if len(person_spans) > before_count:
                break

    # Person directly responsible for work: 张三负责… / 由李四牵头… Medium evidence.
    for verb in re.finditer(r"负责|承担|主导|牵头|主持|分管|带领", text):
        prefix_end = subject_end(verb.start())
        if add_subject_list(prefix_end, 0.79, "zh:person_responsible", "medium"):
            continue
        for length in (4, 3, 2):
            s = prefix_end - length
            if s < 0:
                continue
            value = text[s:prefix_end]
            if _name_problem(value, set(cfg.get("person_stop_words", []))) or not any(value.startswith(x) for x in cfg["surnames"]):
                continue
            # Do not take a role fragment as a name: 财务负责/经理负责.
            add_person(s, prefix_end, 0.79, "zh:person_responsible", "medium")
            break

    # Titles with unambiguous named-person evidence are high confidence.
    high_titles = []
    for start, end, value, _ in job_spans:
        evidence = any(start <= pe and ps < end or (abs(start - pe) <= 1) or (abs(ps - end) <= 1) for ps, pe in person_spans)
        # The same sentence having a title and a person is enough only when the
        # title is not a bare generic mention in an unrelated clause.
        if not evidence and person_spans:
            left = max(text.rfind(ch, 0, start) for ch in "。！？!?；;\n")
            right_candidates = [text.find(ch, end) for ch in "。！？!?；;\n" if text.find(ch, end) >= 0]
            right = min(right_candidates) if right_candidates else len(text)
            evidence = any(sc > left and sc < right for sc in (pe for _, pe in person_spans))
        level = "high" if evidence else "medium"
        conf = 0.91 if evidence else 0.70
        high_titles.append((start, end, value, conf, level))
    # Restrict dept confidence automatically only when actually named. Every
    # department span already required a named prefix and 2+ CJK chars.
    for start, end, value, conf, level in high_titles:
        emit(start, end, "job_title", "职务", conf, "zh:job_title_context", level, 67)

    # A department adjacent to a recognized role (财务部+部长) inherits strong
    # evidence; a bare suffix-only mention stays medium and awaits review.
    for start, end, value in dept_spans:
        has_role = any(abs(j[0] - end) <= 1 or abs(j[1] - start) <= 1 for j in job_spans)
        before = text[max(0, start - 8):start]
        after = text[end:end + 8]
        has_structure = any(token in before for token in ("公司", "集团", "医院", "学校", "大学", "政府", "研究院", "研究所", "中心", "部门", "内设", "下设", "所属", "所在"))
        has_responsibility = any(after.lstrip("：:，,、 \t").startswith(token) for token in _DEPT_RESPONSIBILITY)
        labelled = start > 0 and text[start - 1] in "：:" and any(token in before for token in ("部门", "内设", "下设", "所属"))
        # A bare table cell such as "研发部"/"设计部" is not enough on its own:
        # it is also common as a generic column value in an employee roster.
        # Lists (财务部、审计部…) or phrases with a responsibility/role supply
        # context and take other branches below. Requiring context here keeps
        # legacy rosters from turning every department column into a pending hit.
        standalone_cell = text.strip() == value
        self_named = len(value) >= 3 and value not in _DEPT_GENERIC_STANDALONE and not standalone_cell
        # Standalone cell values such as "研发部" lack structural evidence and
        # are ambiguous with ordinary wording. A complete, distinctive dictionary
        # name still deserves a medium-confidence review candidate; generic 办公室
        # or shorter role fragments require actual relation context.
        if not (has_role or has_structure or has_responsibility or labelled or self_named):
            continue
        if has_role:
            confidence, rule, level = 0.90, "zh:department_role", "high"
        elif has_structure or has_responsibility or labelled:
            confidence, rule, level = 0.78, "zh:department_context", "medium"
        else:
            confidence, rule, level = 0.72, "zh:department_dictionary", "medium"
        emit(
            start, end, "department", "部门",
            confidence, rule, level, 60,
        )

    return found
