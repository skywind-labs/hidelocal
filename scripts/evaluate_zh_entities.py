#!/usr/bin/env python3
"""Evaluate contextual Chinese entity rules on the bundled synthetic benchmark.

The JSONL benchmark is authored for regression/error analysis. It is *not* a
real business corpus and must not be presented as stage-4 evaluation data.
Each record contains ``text`` and ``entities``; an entity names a literal
``surface`` (first occurrence unless ``occurrence`` is supplied) and a label.

Run from the repository root:
    python scripts/evaluate_zh_entities.py
    python scripts/evaluate_zh_entities.py --format json --output artifacts/zh_entities_eval.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from offline_mask.detectors.zh_entities import clear_config_cache, detect_zh_entities  # noqa: E402

LABELS = ("person_mention", "job_title", "department", "organization_mention", "project_name_context")
DEFAULT_DATASET = ROOT / "config" / "zh_entities_eval.jsonl"
Span = tuple[int, int, str]


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            if not isinstance(record.get("id"), str) or not isinstance(record.get("text"), str):
                raise ValueError(f"第 {line_no} 行缺少字符串 id/text")
            if not isinstance(record.get("entities", []), list):
                raise ValueError(f"第 {line_no} 行 entities 必须是数组")
            records.append(record)
    ids = [record["id"] for record in records]
    if len(set(ids)) != len(ids):
        raise ValueError("评测集存在重复 id")
    return records


def resolve_gold(record: dict[str, Any]) -> set[Span]:
    text = record["text"]
    gold: set[Span] = set()
    for item in record.get("entities", []):
        surface = item["surface"]
        label = item["label"]
        if label not in LABELS:
            raise ValueError(f"{record['id']}: 未知标签 {label}")
        occurrence = int(item.get("occurrence", 1))
        start = -1
        for _ in range(occurrence):
            start = text.find(surface, start + 1)
            if start < 0:
                raise ValueError(f"{record['id']}: surface 不在文本中 {surface!r}")
        gold.add((start, start + len(surface), label))
    return gold


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def _span_dict(span: Span, text: str) -> dict[str, Any]:
    start, end, label = span
    return {"start": start, "end": end, "label": label, "surface": text[start:end]}


def evaluate(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    clear_config_cache()
    counts: dict[str, dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0, "support": 0})
    errors: list[dict[str, Any]] = []
    positive_total = 0
    positive_exact = 0
    negative_total = 0
    negative_with_fp = 0
    for record in records:
        text = record["text"]
        gold = resolve_gold(record)
        predicted = {(hit.start, hit.end, hit.label) for hit in detect_zh_entities(text, "eval") if hit.label in LABELS}
        if gold:
            positive_total += 1
            if predicted == gold:
                positive_exact += 1
        else:
            negative_total += 1
            if predicted:
                negative_with_fp += 1
        matched = gold & predicted
        missing = gold - predicted
        extra = predicted - gold
        for _, _, label in matched:
            counts[label]["tp"] += 1
        for _, _, label in extra:
            counts[label]["fp"] += 1
        for _, _, label in missing:
            counts[label]["fn"] += 1
        for _, _, label in gold:
            counts[label]["support"] += 1
        if missing or extra:
            errors.append({"id": record["id"], "text": text, "missing": [_span_dict(s, text) for s in sorted(missing)], "extra": [_span_dict(s, text) for s in sorted(extra)]})

    def metrics(bucket: dict[str, int]) -> dict[str, Any]:
        tp, fp, fn = bucket["tp"], bucket["fp"], bucket["fn"]
        precision = _ratio(tp, tp + fp)
        recall = _ratio(tp, tp + fn)
        return {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "support": bucket["support"],
            "precision": round(precision, 6),
            "recall": round(recall, 6),
            "f1": round(_ratio(2 * precision * recall, precision + recall), 6),
            # Micro false-positive rate = 1 - precision; false-negative rate = 1 - recall.
            "false_positive_rate": round(1 - precision if tp + fp else 0.0, 6),
            "false_negative_rate": round(1 - recall if tp + fn else 0.0, 6),
        }

    total = {"tp": sum(c["tp"] for c in counts.values()), "fp": sum(c["fp"] for c in counts.values()), "fn": sum(c["fn"] for c in counts.values()), "support": sum(c["support"] for c in counts.values())}
    return {
        "dataset": {"type": "synthetic-authored", "positive_records": positive_total, "negative_records": negative_total, "note": "仅用于规则回归与错误分析，不代表真实业务语料或总体泛化能力。"},
        "overall": metrics(total),
        "by_label": {label: metrics(counts[label]) for label in LABELS},
        "positive_sentences": {"total": positive_total, "exact_match": positive_exact, "exact_match_rate": round(_ratio(positive_exact, positive_total), 6)},
        "negative_sentences": {"total": negative_total, "with_false_positive": negative_with_fp, "false_positive_sentence_rate": round(_ratio(negative_with_fp, negative_total), 6), "clean_pass_rate": round(1 - _ratio(negative_with_fp, negative_total), 6)},
        "errors": errors,
    }


def render_markdown(result: dict[str, Any], dataset_path: Path, digest: str) -> str:
    lines = [
        "# 中文上下文实体规则评测（合成回归集）",
        "",
        f"- 数据集：`{dataset_path.as_posix()}`（sha256 `{digest}`）",
        "- 性质：人工编写的**合成回归测试集**，不是经授权的真实业务语料；结果只用于发现规则问题，不能外推为生产准确率。",
        f"- 标注正例 {result['dataset']['positive_records']} 条，纯负例 {result['dataset']['negative_records']} 条；按 (start, end, label) 精确匹配。",
        "",
        "## 总体（micro）",
        "",
        "| TP | FP | FN | Precision | Recall | F1 | 误报率 1-Precision | 漏报率 1-Recall |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|",
        "| {tp} | {fp} | {fn} | {precision:.2%} | {recall:.2%} | {f1:.2%} | {false_positive_rate:.2%} | {false_negative_rate:.2%} |".format(**result["overall"]),
        "",
        "## 分类（micro exact-span）",
        "",
        "| 标签 | 支持数 | TP | FP | FN | Precision | Recall | F1 | 误报率 1-Precision | 漏报率 1-Recall |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for label, m in result["by_label"].items():
        lines.append(f"| {label} | {m['support']} | {m['tp']} | {m['fp']} | {m['fn']} | {m['precision']:.2%} | {m['recall']:.2%} | {m['f1']:.2%} | {m['false_positive_rate']:.2%} | {m['false_negative_rate']:.2%} |")
    p = result["positive_sentences"]
    n = result["negative_sentences"]
    lines += [
        "",
        "## 整句指标",
        "",
        f"- 正例整句完全匹配：{p['exact_match']}/{p['total']}（{p['exact_match_rate']:.2%}）。",
        f"- 纯负例误报句：{n['with_false_positive']}/{n['total']}（{n['false_positive_sentence_rate']:.2%}）；负例无任何误报通过率：{n['clean_pass_rate']:.2%}。",
        "",
        "## 错误分析",
        "",
    ]
    if not result["errors"]:
        lines.append("当前合成集无精确边界/标签错误。注意：这不等同于真实世界零误报或零漏报。")
    else:
        for error in result["errors"]:
            lines.append(f"- `{error['id']}` {error['text']}")
            if error["missing"]:
                lines.append("  - 漏报：" + "；".join(f"{item['surface']}[{item['label']}@{item['start']}:{item['end']}]" for item in error["missing"]))
            if error["extra"]:
                lines.append("  - 误报：" + "；".join(f"{item['surface']}[{item['label']}@{item['start']}:{item['end']}]" for item in error["extra"]))
    lines += [
        "",
        "## 口径说明",
        "",
        "- 词级误报率采用 1-Precision（FP/(TP+FP)），漏报率采用 1-Recall（FN/(TP+FN)）；同时单列纯负例句级误报。",
        "- 本脚本评估的是中文上下文规则识别器，不包含内置证件/手机号/邮箱/银行卡识别器，也不替代导出后的安全门校验。",
        "- 阶段 4 要求的经授权真实业务脱敏语料与更大规模评测尚未执行；不能以本合成集结果替代。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    dataset = args.dataset.resolve()
    raw = dataset.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    result = evaluate(load_jsonl(dataset))
    result["dataset"]["path"] = dataset.as_posix()
    result["dataset"]["sha256"] = digest
    text = render_markdown(result, dataset, digest) if args.format == "markdown" else json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
