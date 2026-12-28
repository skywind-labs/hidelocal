"""Train the optional, bundled statistical NER scorer without any network use.

Only this development-time script imports scikit-learn.  Runtime detection reads
the exported JSON weights with pure Python.  All names, organizations and
sentences below are generated fictional examples; coincidental similarity to a
real person or company is unintentional.

Usage (from app/):
    python scripts/train_local_stat_ner.py
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import numpy as np
from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from offline_mask.detectors import stat_ner as ner  # noqa: E402

SEED = 20261224
MODEL_PATH = ROOT / "src" / "offline_mask" / "detectors" / "stat_ner_model.json"

PERSON_CONTEXTS = (
    "{}负责本次项目。", "请{}于周五前确认。", "本次由{}经办，联系电话略。", "会议纪要由{}整理并归档。",
    "负责人{}已审核通过。", "请将材料交给{}。", "感谢{}对项目的支持。", "{}，您好，请查收附件。",
    "经办人员为{}。", "{}提交的申请已收到。", "经研究，同意{}参加本次培训。", "{}签字后交回办公室。",
    "这件事需要{}亲自处理。", "材料审核人：{}。", "请通知{}按时参会。", "{}，请尽快回复邮件。",
)
ORG_CONTEXTS = (
    "{}负责本次项目实施。", "经研究决定，由{}承担该任务。", "我们已与{}签署框架协议。", "供应商{}已提交报价。",
    "会议同意委托{}开展评估。", "{}的联系人请见附件。", "材料由{}提供并归档。", "请将款项支付给{}。",
    "采购部门正在审核{}的资质。", "{}是一家注册在本地的企业。", "本次合作方为{}。", "我们收到了{}发来的函件。",
)
NEGATIVE_TEXTS = (
    "该公司负责本次项目。", "本公司已审核相关材料。", "请贵公司于周五前回复。", "子公司负责本地业务。",
    "分公司已完成登记。", "总公司同意了这项申请。", "相关公司需要补充材料。", "合作单位是一家公司。",
    "目标公司尚待确认。", "上述公司均未提交报价。", "有关公司请及时联系。", "每家公司都可以报名。",
    "这家公司的工作人员已到场。", "那家公司没有参加评审。", "该集团有限公司负责运营。", "本公司科技有限公司负责审核。",
    "项目由我们委托的律师事务所提供咨询。", "请该公司于本周五前提交材料。", "一家信息科技有限公司参与投标。",
    "本公司为有限责任公司。", "合作方是一家科技有限公司。", "供应商为上述公司。", "我们联系了相关公司。",
)
INDUSTRY_SUFFIX_COMBOS = (
    ("科技", "有限公司"), ("信息", "有限公司"), ("网络", "科技有限公司"), ("智能", "科技有限公司"),
    ("数据", "有限公司"), ("商贸", "有限公司"), ("软件", "股份有限公司"), ("生物", "科技有限公司"),
    ("医药", "有限公司"), ("能源", "集团有限公司"), ("文化", "传媒有限公司"), ("教育", "咨询有限公司"),
    ("管理", "咨询有限公司"), ("实业", "有限公司"), ("投资", "有限公司"), ("物流", "有限公司"),
    ("供应链", "管理有限公司"), ("材料", "有限公司"), ("工程", "有限公司"), ("精密", "制造有限公司"),
    ("新能源", "科技有限公司"), ("数字", "科技有限公司"), ("环保", "科技有限公司"), ("健康", "管理有限公司"),
    ("科技有限公司", "有限公司"), ("信息", "服务有限公司"), ("网络", "科技有限公司"), ("贸易", "有限公司"),
    ("设计", "有限公司"), ("发展", "集团有限公司"),
)
TRAIN_BRANDS = (
    "晨星", "星河", "远帆", "青禾", "云杉", "海川", "新程", "明远", "嘉木", "博雅", "启航", "嘉合",
    "同心", "安澜", "朗润", "松岚", "泽川", "知远", "北辰", "南风", "云栖", "澄川", "清和", "衡远",
    "景行", "知微", "观澜", "远川", "嘉润", "青云", "海岳", "明德",
)
VALID_BRANDS = ("晨禾", "星帆", "远杉", "青川", "云程", "海远", "新木", "明雅", "嘉航", "博合", "启同", "安润")
TEST_BRANDS = ("岚川", "松禾", "北辰", "南帆", "澄远", "衡杉", "景航", "观澜", "瀚辰", "柏川", "栖梧", "望舒")
GIVEN_ONE = "伟芳娜敏静丽强磊军洋勇艳杰娟涛明超秀霞平刚桂英华玉梅鑫欣晨宁宇涵轩然泽睿哲辰逸立新志远建国振华海燕国庆志强雪梅家豪俊杰佳怡梦琪雅雯清荷彦霖思齐若谷"
GIVEN_TWO_POOL = "晓岚明远嘉宁子涵雨桐思源文博诗景行安知夏星清和可欣一鸣"
NEGATIVE_NAMES = ("项目", "方面", "方向", "方法", "方案", "方式", "周报", "周末", "周期", "高度", "高效", "金额", "金融", "风险", "电话", "邮箱", "联系", "负责", "处理", "审批", "合同", "财务", "时间", "日期", "工作", "单元", "结论", "陆续", "张贴", "陈述", "陈列", "胡说", "马车", "马上", "朱红", "石阶", "金库", "江湖", "海洋", "高手", "林区", "林子", "程度", "苏醒", "何时", "钟表", "陆地", "银行", "郑重", "谢谢")


def generated_names(rng: random.Random, count: int, surnames: list[str]) -> list[str]:
    names: list[str] = []
    while len(names) < count:
        surname = rng.choice(surnames)
        if rng.random() < 0.38:
            given = rng.choice(GIVEN_ONE)
        else:
            a, b = rng.sample(GIVEN_TWO_POOL, 2)
            given = a + b
        name = surname + given
        if name not in names:
            names.append(name)
    return names


def generated_orgs(rng: random.Random, count: int, brands: tuple[str, ...]) -> list[str]:
    orgs: list[str] = []
    while len(orgs) < count:
        style = rng.random()
        brand = rng.choice(brands)
        if style < 0.66:
            token, tail = rng.choice(INDUSTRY_SUFFIX_COMBOS)
            org = brand + token + tail
        elif style < 0.82:
            org = brand + rng.choice(("科技有限公司", "集团有限公司", "股份有限公司", "管理咨询有限公司"))
        elif style < 0.93:
            org = brand + rng.choice(("集团", "公司", "银行", "医院", "大学", "研究院", "中心", "事务所", "工作室", "基金会"))
        else:
            org = brand + rng.choice(("第一", "联合", "专业", "创新")) + rng.choice(("科技有限公司", "信息有限公司", "技术中心", "研究院"))
        if org not in orgs:
            orgs.append(org)
    return orgs


def make_texts(rng: random.Random, names: list[str], orgs: list[str]) -> list[tuple[str, set[str]]]:
    texts: list[tuple[str, set[str]]] = []
    for name in names:
        for template in PERSON_CONTEXTS:
            texts.append((template.format(name), {name}))
    for org in orgs:
        for template in ORG_CONTEXTS:
            texts.append((template.format(org), {org}))
    return texts


def examples_for(kind: str, texts: list[tuple[str, set[str]]]) -> tuple[list[dict[str, float]], np.ndarray]:
    rows: list[dict[str, float]] = []
    labels: list[int] = []
    for text, truth in texts:
        if kind == "PER":
            for start, end, value in ner._iter_person_windows(text):
                if value in ner._PERSON_STOPS:
                    continue
                candidate = ner.SpanCandidate(start, end, value, "PER")
                rows.append({f: 1.0 for f in ner.extract_features(candidate, text)})
                labels.append(1 if value in truth else 0)
        else:
            for candidate in ner._iter_org_windows(text):
                if candidate.value in ner._ORG_STOPS:
                    continue
                rows.append({f: 1.0 for f in ner.extract_features(candidate, text)})
                labels.append(1 if candidate.value in truth else 0)
    return rows, np.asarray(labels, dtype=int)


def fit_model(kind: str, texts: list[tuple[str, set[str]]], validation: list[tuple[str, set[str]]]) -> dict:
    rows, labels = examples_for(kind, texts)
    val_rows, val_labels = examples_for(kind, validation)
    vectorizer = DictVectorizer(sparse=True)
    matrix = vectorizer.fit_transform(rows)
    val_matrix = vectorizer.transform(val_rows)
    classifier = LogisticRegression(C=2.5, class_weight="balanced", max_iter=3000, solver="liblinear", random_state=SEED)
    classifier.fit(matrix, labels)
    probabilities = classifier.predict_proba(val_matrix)[:, 1]
    best = (-1.0, 0.5)
    best_f1 = (-1.0, 0.5, 0.0, 0.0)
    for threshold in np.arange(0.30, 0.921, 0.01):
        predicted = probabilities >= threshold
        tp = int(np.sum((predicted == 1) & (val_labels == 1)))
        fp = int(np.sum((predicted == 1) & (val_labels == 0)))
        fn = int(np.sum((predicted == 0) & (val_labels == 1)))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        # Candidate-level precision is intentionally favoured; reviewer can restore
        # any missed candidate manually.  F1 breaks ties.
        if (f1, threshold) > (best_f1[0], best_f1[1]):
            best_f1 = (f1, round(float(threshold), 2), precision, recall)
        if precision >= 0.93 and (f1, threshold) > (best[0], best[1]):
            best = (f1, round(float(threshold), 2))
    if best[0] < 0:
        best = (best_f1[0], best_f1[1])
    threshold = best[1]
    names = list(vectorizer.get_feature_names_out())
    coefficients = classifier.coef_[0]
    weights = {
        name: round(float(weight), 8)
        for name, weight in zip(names, coefficients)
        if abs(float(weight)) >= 0.00001
    }
    return {
        "bias": round(float(classifier.intercept_[0]), 8), "weights": weights, "threshold": threshold,
        "_stats": {
            "candidates": int(len(labels)), "positives": int(labels.sum()), "negative": int(len(labels) - labels.sum()),
            "validation_candidates": int(len(val_labels)), "validation_positives": int(val_labels.sum()),
            "validation_f1_at_threshold": round(best[0], 4), "validation_precision_at_threshold": round(best_f1[2], 4) if best_f1[1] == threshold else None,
            "validation_recall_at_threshold": round(best_f1[3], 4) if best_f1[1] == threshold else None, "features": len(names),
        },
    }


def evaluate_span_level(heldout: list[tuple[str, set[str]]]) -> dict:
    ner.load_model.cache_clear()
    counts = {"PER": [0, 0, 0], "ORG": [0, 0, 0]}
    errors: list[dict[str, list[str]]] = []
    for text, truth in heldout:
        predictions = ner.detect_statistical_entities(text, "heldout")
        for kind, label in (("PER", "person_name"), ("ORG", "organization")):
            expected = {value for value in truth if (value.startswith(tuple(ner._ORG_MARKERS)) is False if kind == "ORG" else True)}
            # Only names of this kind are expected in the corresponding contexts.
            if kind == "PER":
                expected = {value for value in truth if value.endswith(tuple()) is False or value in text}
                expected = {value for value in truth if not any(value.endswith(suf) for suf in ner.ORG_SUFFIXES)}
            else:
                expected = {value for value in truth if any(value.endswith(suf) for suf in ner.ORG_SUFFIXES)}
            predicted = {text[c.start:c.end] for c in predictions if c.label == label}
            tp = len(expected & predicted)
            fp = len(predicted - expected)
            fn = len(expected - predicted)
            counts[kind][0] += tp
            counts[kind][1] += fp
            counts[kind][2] += fn
            if (fp or fn) and len(errors) < 8:
                errors.append({"text": text, "expected": sorted(expected), "predicted": sorted(predicted)})
    metrics = {"heldout_sentences": len(heldout), "sample_errors": errors}
    for kind, (tp, fp, fn) in counts.items():
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        metrics[kind.lower()] = {"tp": tp, "fp": fp, "fn": fn, "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}
    return metrics


def main() -> None:
    rng = random.Random(SEED)
    all_surnames = list(ner.COMMON_SURNAMES) + list(ner.COMPOUND_SURNAMES)
    heldout_surnames = all_surnames[::7]
    train_surnames = [item for index, item in enumerate(all_surnames) if index % 7 != 0]
    train_names = generated_names(rng, 420, train_surnames)
    validation_names = generated_names(rng, 90, train_surnames[1::3])
    test_names = generated_names(rng, 120, heldout_surnames)
    train_orgs = generated_orgs(rng, 150, TRAIN_BRANDS)
    validation_orgs = generated_orgs(rng, 45, VALID_BRANDS)
    test_orgs = generated_orgs(rng, 70, TEST_BRANDS)
    negative_name_texts = [(template.format(name), set()) for name in NEGATIVE_NAMES for template in PERSON_CONTEXTS[:10]]
    negative_org_texts = [(text, set()) for text in NEGATIVE_TEXTS]
    train_texts = make_texts(rng, train_names, train_orgs) + negative_name_texts + negative_org_texts
    validation_texts = make_texts(rng, validation_names, validation_orgs) + [(template.format(name), set()) for name in NEGATIVE_NAMES[10:] for template in PERSON_CONTEXTS[:6]]
    rng.shuffle(train_texts)
    rng.shuffle(validation_texts)
    person = fit_model("PER", train_texts, validation_texts)
    organization = fit_model("ORG", train_texts, validation_texts)
    payload = {
        "format": "offline-stat-ner-v1",
        "metadata": {
            "name": "bundled synthetic statistical candidate scorer", "version": "1.0.0", "algorithm": "DictVectorizer + logistic regression (candidate-level)",
            "training_sentences": len(train_texts), "training_seed": SEED, "training_scope": "synthetic fictional Chinese names and organizations; optional free-text PER/ORG only; no addresses",
            "runtime_dependencies": "Python standard library only", "threshold_policy": "maximize validation F1, preferring thresholds with precision >= 0.93 when available",
            "person_training": person["_stats"], "organization_training": organization["_stats"],
        },
        "person": {"bias": person["bias"], "weights": person["weights"], "threshold": person["threshold"]},
        "organization": {"bias": organization["bias"], "weights": organization["weights"], "threshold": organization["threshold"]},
    }
    MODEL_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    heldout = ([(template.format(name), {name}) for name in test_names for template in PERSON_CONTEXTS]
               + [(template.format(org), {org}) for org in test_orgs for template in ORG_CONTEXTS]
               + [(template.format(name), set()) for name in NEGATIVE_NAMES for template in PERSON_CONTEXTS[:8]]
               + negative_org_texts)
    metrics = evaluate_span_level(heldout)
    payload["metadata"]["heldout_synthetic_metrics"] = metrics
    MODEL_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(payload["metadata"], ensure_ascii=False, indent=2))
    print(f"model bytes: {MODEL_PATH.stat().st_size}")


if __name__ == "__main__":
    main()
