"""保守的本地标签锚定实体候选（可选扩展，不依赖模型或网络）。

这不是通用统计 NER，而是高精度低召回的第一层辅助：只识别显式
“标签：值”结构中的姓名、机构、地址、职位与关系，并保留上下文边界与停用词。
扩展规则未启用时不会调用本模块；最终仍由人工在审阅台确认或取消。
"""

from __future__ import annotations

import re
from typing import Iterable

from ..domain.contracts import Candidate

_END = r"(?=$|[\s，,。；;、/|｜)）(（【】\[\]<>《》\"“”:：\-—])"
_COMMON_STOPS = {
    "待定", "待补充", "未填写", "未提供", "暂无", "无", "未知", "匿名",
    "示例", "虚构", "略", "略。", "null", "none", "n/a", "test",
}
_PERSON_STOPS = _COMMON_STOPS | {"姓名", "联系人", "负责人", "经办人", "收件人", "签字人"}
_ORG_STOPS = _COMMON_STOPS | {"公司", "单位", "机构", "组织", "企业", "合作方", "合作单位", "供应商", "客户"}
_ADDRESS_STOPS = _COMMON_STOPS | {"地址", "住址", "住所", "通讯地址", "联系地址"}
_JOB_STOPS = _COMMON_STOPS | {"职位", "职务", "岗位", "职称", "头衔", "负责人", "员工", "工作人员"}
_RELATION_STOPS = _COMMON_STOPS | {"关系", "身份关系", "亲属关系", "家庭关系", "社会关系", "见附件", "详见附件"}


def _alternation(items: Iterable[str]) -> str:
    return "|".join(re.escape(x) for x in sorted(items, key=len, reverse=True))


_PERSON_ANCHORS = (
    "法定代表人", "法人代表", "项目负责人", "授权代表", "联系人", "负责人", "经办人",
    "收件人", "签字人", "委托人", "受托人", "负责人姓名", "客户经理", "姓名",
)
_ORG_ANCHORS = (
    "合作单位", "合作方", "供应商", "开户银行", "开户行", "工作单位", "单位名称",
    "机构名称", "公司名称", "客户名称", "甲方", "乙方", "丙方", "付款方", "收款方",
    "签约方", "采购方", "销售方", "公司", "单位", "机构", "组织", "企业", "客户",
)
_ADDRESS_ANCHORS = (
    "通讯地址", "通信地址", "联系地址", "注册地址", "办公地址", "收货地址", "户籍地址",
    "住址", "住所", "地址",
)
_JOB_ANCHORS = ("职位", "职务", "岗位", "职称", "头衔", "担任职务")
_RELATION_ANCHORS = (
    "与原单位关系", "与甲方关系", "家庭成员关系", "社会关系", "亲属关系", "家庭关系", "身份关系", "关系",
)

_RULES: tuple[tuple[str, str, str, re.Pattern[str], set[str], float, int], ...] = (
    (
        "ner:labeled_person", "person_name", "姓名",
        re.compile(rf"(?:{_alternation(_PERSON_ANCHORS)})\s*[:：]\s*(?P<value>[\u4e00-\u9fff·]{{2,8}}){_END}"),
        _PERSON_STOPS, 0.76, 44,
    ),
    (
        "ner:labeled_org", "organization", "机构",
        re.compile(rf"(?:{_alternation(_ORG_ANCHORS)})\s*[:：]\s*(?P<value>[A-Za-z0-9\u4e00-\u9fff·&（）()]{{2,60}}){_END}"),
        _ORG_STOPS, 0.74, 43,
    ),
    (
        "ner:labeled_address", "address", "地址",
        re.compile(rf"(?:{_alternation(_ADDRESS_ANCHORS)})\s*[:：]\s*(?P<value>[A-Za-z0-9\u4e00-\u9fff·\-—#（）()]{{4,80}}){_END}"),
        _ADDRESS_STOPS, 0.72, 42,
    ),
    (
        "ner:labeled_job_title", "job_title", "职位",
        re.compile(rf"(?:{_alternation(_JOB_ANCHORS)})\s*[:：]\s*(?P<value>[A-Za-z0-9\u4e00-\u9fff·/（）()]{{2,30}}){_END}"),
        _JOB_STOPS, 0.69, 41,
    ),
    (
        "ner:labeled_relation", "relationship", "关系",
        re.compile(rf"(?:{_alternation(_RELATION_ANCHORS)})\s*[:：]\s*(?P<value>[\u4e00-\u9fff·]{{1,12}}){_END}"),
        _RELATION_STOPS, 0.67, 40,
    ),
)
_ORG_REJECT = {"上述", "以下", "相关", "有关", "其他", "其他单位", "本公司", "我司", "贵司"}
_SENTENCE_TAIL = re.compile(r"(?:负责|提供|承担|签署|签订|同意|确认|填写|联系|发送|提交|收到|办理|申请|所在|地址|电话|手机|邮箱|项目|合同|附件)")


def detect_labeled_entities(text: str, unit_id: str) -> list[Candidate]:
    if not text or not any(ch in text for ch in ":："):
        return []
    found: list[Candidate] = []
    for rule_id, label, display, pattern, stops, confidence, priority in _RULES:
        for match in pattern.finditer(text):
            value = match.group("value").strip()
            if not value or value.lower() in stops or value in _ORG_REJECT:
                continue
            # 长值里若出现谓词/下一字段线索，说明是自由句而非实体名，交给人工补标。
            if _SENTENCE_TAIL.search(value):
                continue
            if label == "organization":
                # 至少两个汉字，排除纯英文缩写/纯符号误报。
                if len(re.findall(r"[\u4e00-\u9fff]", value)) < 2:
                    continue
                # 值内部出现下一项“标签：”时截断，避免吞入后续字段。
                cut = re.search(r"[\u4e00-\u9fff]{1,8}[:：]", value)
                if cut:
                    value = value[: cut.start()].rstrip()
                    if len(value) < 2:
                        continue
            if label == "address":
                # 至少含一个汉字/数字并命中常见地址结构词，排除“地址：见附件”。
                if not re.search(r"[0-9]", value) and not re.search(r"[路街道巷弄号楼室区县市镇村乡省苑座层栋]", value):
                    continue
            if label == "person_name":
                # 纯“小/老+姓”或带间隔号的少数民族姓名均保留；排除整句被误收。
                if value.endswith(("负责", "联系", "签字", "填写")):
                    continue
            if label == "job_title":
                # 职位至少两个汉字；排除“职位：待定/无”和整句谓词。
                if len(re.findall(r"[\u4e00-\u9fff]", value)) < 2:
                    continue
            if label == "relationship":
                if value in {"无", "没有", "待定", "不详"} or "负责" in value or "详见" in value:
                    continue
            start = match.start("value")
            end = start + len(value)
            found.append(
                Candidate(
                    unit_id=unit_id, start=start, end=end, label=label, display_label=display,
                    source="builtin", confidence=confidence, rule_id=rule_id, priority=priority,
                )
            )
    return found
