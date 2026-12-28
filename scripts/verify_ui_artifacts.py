"""Independent acceptance checks for the artifacts downloaded by the real-browser E2E.

This verifier deliberately does not import the application's masking engines or
vault code. It reads OOXML with python-docx / openpyxl and inspects ZIP members
and relationships with the standard library. All names and records are synthetic.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

from docx import Document
from openpyxl import load_workbook

ORIGINAL_SHA256 = {
    "docx": "116706fa8eb4fcbd21c7e5edbdbef97864a1f3c131528cc3546e4c6663bbb4ca",
    "xlsx": "4f88a9d8fe84cd4dbb36c9f34786f713c887de5dbaddcb4ec4e0307d82c94fc7",
}
EXPECTED_EXPORT = "exp_cc5571dffd674c8cbca5"
EXPECTED_PROJECT = "prj_ffdc36d8dd8242f2bee5"
EXPECTED_STATS = {"files": 2, "hits": 36, "accepted": 35, "rejected": 1, "manual": 1}
# The two deliberate non-redactions in the browser run (cell coordinates in the visible sheet).
XLSX_KEPT_ORIGINAL = {"D5", "C7"}
DANGEROUS_MEMBER_PARTS = (
    "vbaproject.bin", "/embeddings/", "/activex/", "/externallinks/", "/macrosheets/", "/customui/",
)
MACRO_OR_OLE_TYPES = ("macroenabled", "vbaproject", "oleobject", "activex")
NS_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_originals(text: str, aliases: list[dict[str, str]]) -> str:
    for pair in sorted(aliases, key=lambda item: len(item["original"]), reverse=True):
        text = text.replace(pair["original"], pair["alias"])
    return text


def replace_aliases(text: str, aliases: list[dict[str, str]]) -> str:
    for pair in sorted(aliases, key=lambda item: len(item["alias"]), reverse=True):
        text = text.replace(pair["alias"], pair["original"])
    return text


def docx_structure(document: Any, aliases: list[dict[str, str]] | None = None) -> dict[str, Any]:
    def mapped(text: str) -> str:
        return replace_originals(text, aliases) if aliases else text

    sections = []
    for section in document.sections:
        sections.append({
            "header": [mapped(p.text) for p in section.header.paragraphs],
            "footer": [mapped(p.text) for p in section.footer.paragraphs],
            "first_header": [mapped(p.text) for p in section.first_page_header.paragraphs],
            "first_footer": [mapped(p.text) for p in section.first_page_footer.paragraphs],
        })
    return {
        "body": [mapped(p.text) for p in document.paragraphs],
        "tables": [
            [[mapped(cell.text) for cell in row.cells] for row in table.rows]
            for table in document.tables
        ],
        "sections": sections,
    }


def all_docx_text(structure: dict[str, Any]) -> list[str]:
    items = list(structure["body"])
    for table in structure["tables"]:
        for row in table:
            items.extend(row)
    for section in structure["sections"]:
        for key in ("header", "footer", "first_header", "first_footer"):
            items.extend(section[key])
    return [item for item in items if item]


def xlsx_structure(workbook: Any, aliases: list[dict[str, str]] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    sheets: list[dict[str, Any]] = []
    texts: list[str] = []
    for sheet in workbook.worksheets:
        cells: list[list[Any]] = []
        for row in sheet.iter_rows():
            values = []
            for cell in row:
                value = cell.value
                if aliases is not None and isinstance(value, str) and cell.coordinate not in XLSX_KEPT_ORIGINAL:
                    value = replace_originals(value, aliases)
                values.append(value)
                if isinstance(value, str):
                    texts.append(value)
            cells.append(values)
        sheets.append({
            "title": sheet.title,
            "state": sheet.sheet_state,
            "max_row": sheet.max_row,
            "max_column": sheet.max_column,
            "cells": cells,
            "merged": sorted(str(item) for item in sheet.merged_cells.ranges),
        })
    return sheets, texts


def inspect_package(path: Path, kind: str) -> dict[str, Any]:
    with zipfile.ZipFile(path) as archive:
        bad_crc = archive.testzip()
        names = archive.namelist()
        disallowed = [
            name for name in names
            if any(part in ("/" + name.lower().replace("\\", "/")) for part in DANGEROUS_MEMBER_PARTS)
            or Path(name).name.lower().startswith("~$")
        ]
        external_relationships: list[str] = []
        relationship_files = 0
        for name in names:
            if not name.lower().endswith(".rels"):
                continue
            relationship_files += 1
            root = ET.fromstring(archive.read(name))
            for relation in root.findall(NS_REL + "Relationship"):
                if relation.get("TargetMode", "").lower() == "external":
                    external_relationships.append(f"{name}:{relation.get('Target')}")
        content_types = archive.read("[Content_Types].xml").decode("utf-8", errors="replace").lower()
        macro_types = [marker for marker in MACRO_OR_OLE_TYPES if marker in content_types]
        required = "word/document.xml" if kind == "docx" else "xl/workbook.xml"
        result = {
            "members": len(names),
            "crc_ok": bad_crc is None,
            "required_main_part": required in names,
            "relationship_files": relationship_files,
            "disallowed_active_parts": disallowed,
            "external_relationships": external_relationships,
            "macro_or_ole_content_types": macro_types,
        }
        if bad_crc is not None or disallowed or external_relationships or macro_types or required not in names:
            raise AssertionError(f"{path.name} package safety/validity check failed: {result}")
        return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-dir", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    app_dir = args.app_dir.resolve()
    artifacts = app_dir / "artifacts" / "e2e-final"
    evidence = artifacts / "evidence"
    downloads = artifacts / "downloads"
    fixtures = app_dir / "fixtures" / "demo"
    checks: list[dict[str, Any]] = []

    def check(name: str, condition: bool, detail: Any) -> None:
        if not condition:
            raise AssertionError(f"{name}: {detail}")
        checks.append({"check": name, "result": "PASS", "detail": detail})

    final_project = json.loads((evidence / "07-final-project.json").read_text(encoding="utf-8"))["project"]
    project_id = final_project["id"]
    stats = final_project["stats"]
    export = final_project["exports"][-1]
    export_id = final_project["lastExportId"]
    check("项目与导出标识", project_id == EXPECTED_PROJECT and export_id == EXPECTED_EXPORT and export["exportId"] == export_id, {"projectId": project_id, "exportId": export_id, "revision": final_project["revision"]})
    check("服务端统计（真实用户操作）", stats == EXPECTED_STATS, stats)

    active = json.loads((evidence / "06-restore.json").read_text(encoding="utf-8"))["activeAliases"]
    check("原始浏览器候选：10 个实体（含手动实体）", len(active) == 10 and len({p["alias"] for p in active}) == 10, {p["alias"]: p["original"] for p in active})

    original_docx = fixtures / "员工入职与薪酬核对表_虚构.docx"
    original_xlsx = fixtures / "供应商结算清单_虚构.xlsx"
    redacted_docx = downloads / original_docx.name
    redacted_xlsx = downloads / original_xlsx.name
    original_hashes = {"docx": sha256(original_docx), "xlsx": sha256(original_xlsx)}
    check("原始测试文件未被改写", original_hashes == ORIGINAL_SHA256, original_hashes)

    exported_by_name = {item["name"]: item for item in export["files"]}
    for path, kind in ((redacted_docx, "docx"), (redacted_xlsx, "xlsx")):
        item = exported_by_name[path.name]
        actual_hash = sha256(path)
        check(f"{kind.upper()} 实下载副本与导出回执哈希一致", actual_hash == item["sha256"] and path.stat().st_size == item["size"] and actual_hash != ORIGINAL_SHA256[kind], {"bytes": item["size"], "sha256": actual_hash, "different_from_original": True})

    packages = {kind: inspect_package(path, kind) for kind, path in (("docx", redacted_docx), ("xlsx", redacted_xlsx))}
    check("OOXML ZIP 完整性、无宏/OLE/ActiveX/外部关系", all(p["crc_ok"] and p["required_main_part"] and p["relationship_files"] > 0 and not p["disallowed_active_parts"] and not p["external_relationships"] and not p["macro_or_ole_content_types"] for p in packages.values()), packages)

    original_document = Document(original_docx)
    redacted_document = Document(redacted_docx)
    original_docx_struct = docx_structure(original_document)
    # P0 manual marks target one selected text span. In this run the single manual mark is
    # XLSX!C5; the two occurrences of the same synthetic name in DOCX were never selected.
    automatic_aliases = [pair for pair in active if pair["alias"] != "〈联系人A〉"]
    expected_docx_struct = docx_structure(original_document, automatic_aliases)
    actual_docx_struct = docx_structure(redacted_document)
    check("DOCX 正文/表格/页眉页脚/首页的可见结构逐项等于预期", actual_docx_struct == expected_docx_struct and actual_docx_struct["body"] != original_docx_struct["body"], {"nonempty_body_paragraphs": sum(bool(t) for t in actual_docx_struct["body"]), "tables": len(actual_docx_struct["tables"]), "sections": len(actual_docx_struct["sections"])})
    docx_items = all_docx_text(actual_docx_struct)
    check("人工补标仅作用于选定位置：DOCX 未选中同名文本保持原样", sum(text.count("林晓岚") for text in docx_items) == 2 and all("〈联系人A〉" not in text for text in docx_items) and any("联系人：林晓岚" in text for text in actual_docx_struct["body"]) and actual_docx_struct["tables"][0][1][0] == "林晓岚", {"unmarked_name_occurrences_in_docx": 2, "manual_alias_in_docx": 0})

    original_book = load_workbook(original_xlsx, data_only=False)
    redacted_book = load_workbook(redacted_xlsx, data_only=False)
    original_xlsx_struct, original_xlsx_texts = xlsx_structure(original_book)
    expected_xlsx_struct, _ = xlsx_structure(original_book, active)
    actual_xlsx_struct, redacted_xlsx_texts = xlsx_structure(redacted_book)
    check("XLSX 每个单元格（含隐藏表）逐项等于预期", actual_xlsx_struct == expected_xlsx_struct, {"sheets": [(s["title"], s["state"], s["max_row"], s["max_column"]) for s in actual_xlsx_struct], "cells_checked": sum(s["max_row"] * s["max_column"] for s in actual_xlsx_struct)})
    visible, hidden = redacted_book.worksheets
    check("XLSX 选择性取消仅保留指定手机号单元格，其同值实体仍在其他位置脱敏", visible["D5"].value == "13800138000" and sum(str(t).count("13800138000") for t in redacted_xlsx_texts) == 1 and sum(str(t).count("〈手机号1〉") for t in redacted_xlsx_texts) == 2 and visible["C5"].value == "〈联系人A〉" and visible["C7"].value == "林晓岚", {"D5": visible["D5"].value, "C5": visible["C5"].value, "C7": visible["C7"].value, "hidden_phone": hidden["B3"].value})
    check("XLSX 隐藏核对表保留隐藏状态且正常脱敏", hidden.sheet_state == "hidden" and visible.sheet_state == "visible" and hidden["B3"].value == "〈手机号1〉" and hidden["B4"].value == "〈邮箱1〉" and hidden["B5"].value == "〈自定义关键词2〉", {"hidden_sheet": hidden.title, "hidden_cells_redacted": ["B3", "B4", "B5"]})

    combined = all_docx_text(actual_docx_struct) + redacted_xlsx_texts
    counts = {}
    for pair in active:
        counts[pair["alias"]] = sum(text.count(pair["alias"]) for text in combined)
    check("已采用脱敏的 35 处与导出中 35 个代号一一对应", sum(counts.values()) == 35 and len(counts) == 10, counts)
    original_text = "\n".join(combined)
    residual = {pair["original"]: original_text.count(pair["original"]) for pair in active}
    expected_residual = {pair["original"]: 0 for pair in active}
    expected_residual["13800138000"] = 1
    expected_residual["林晓岚"] = 3
    check("可见文本中原文残留仅为明确未替换项（1 处取消 + 3 处未补标同名）", residual == expected_residual, residual)
    check("原始敏感示例确实存在于测试源（负控）", original_docx_struct["body"] != actual_docx_struct["body"] and any("13800138000" in t for t in original_xlsx_texts) and any("林晓岚" in t for t in original_xlsx_texts) and len([s for s in original_xlsx_texts if "13800138000" in s]) == 3 and len([s for s in original_xlsx_texts if "林晓岚" in s]) == 2, {"original_xlsx_phone_cells": len([s for s in original_xlsx_texts if "13800138000" in s]), "original_xlsx_name_cells": len([s for s in original_xlsx_texts if "林晓岚" in s])})

    map_files = list(downloads.glob("alias-map-*.json"))
    check("仅下载一份映射 JSON", len(map_files) == 1, [p.name for p in map_files])
    mapping_path = map_files[0]
    raw_mapping = mapping_path.read_text(encoding="utf-8")
    mapping = json.loads(raw_mapping)
    expected_refs = {f"vault://project/{project_id}/entities/{item['entityId']}" for item in mapping["entities"]}
    check("映射 schema / 项目 / 修订 / 无冲突", mapping["schema"] == "lm.alias-map/1" and mapping["projectId"] == project_id and mapping["revision"] == 6 and mapping["conflicts"] == [], {k: mapping[k] for k in ("schema", "projectId", "revision", "hideAliasVariantsOnExport", "conflicts")})
    check("映射含 10 个唯一实体，代号与别名变体正确", len(mapping["entities"]) == 10 and len({item["entityId"] for item in mapping["entities"]}) == 10 and {item["entityId"]: item["mainAlias"] for item in mapping["entities"]} == {item["entityId"]: item["alias"] for item in final_project["entities"]} and all(item["mainAlias"] == item["variants"][0] and item["variants"] == [item["mainAlias"]] for item in mapping["entities"]), [item["mainAlias"] for item in mapping["entities"]])
    check("映射只保留 Vault 引用与 HMAC 主题键，不内嵌原值", all(item["originalRef"] in expected_refs for item in mapping["entities"]) and {item["originalRef"] for item in mapping["entities"]} == expected_refs and all(re.fullmatch(r"hmac-sha256:base64url:[A-Za-z0-9_-]{43}", item["subjectKey"]) for item in mapping["entities"]) and all(pair["original"] not in raw_mapping for pair in active), {"plaintext_originals_found": sum(pair["original"] in raw_mapping for pair in active), "vault_refs": len(expected_refs), "subject_key_algorithm": "HMAC-SHA-256"})
    private_mapping_path = Path(export["mappingPath"])
    private_mapping = json.loads(private_mapping_path.read_text(encoding="utf-8"))
    check("下载映射与导出账本私有映射内容一致（JSON 语义相同；传输时压缩空白）", mapping == private_mapping, {"download_sha256": sha256(mapping_path), "private_sha256": sha256(private_mapping_path), "download_bytes": mapping_path.stat().st_size, "private_bytes": private_mapping_path.stat().st_size, "json_equal": True})

    restore = json.loads((evidence / "06-restore.json").read_text(encoding="utf-8"))
    computed = replace_aliases(restore["aiReply"], active)
    check("外部 AI 文本还原：实际 UI=API=独立按代号表计算的结果", computed == restore["expectedRestored"] == restore["actualRestored"] == restore["restoreApi"]["text"], {"characters": len(computed), "replaced": restore["restoreApi"]["replaced"], "usedAliases": restore["restoreApi"]["usedAliases"], "exportId": restore["restoreApi"]["exportId"]})
    check("还原仅替换已选导出中的命中代号；未知代号与未匹配占位保持", restore["restoreApi"]["replaced"] == restore["expectedReplaced"] == 10 and restore["restoreApi"]["usedAliases"] == 10 and "未匹配代号应保留：〈手机号99〉、〈自定义关键词1〉。" in computed and all(code in computed for code in ("〈手机号99〉", "〈自定义关键词1〉")) and restore["restoreUiText"]["heading"] == "原始信息已还原", {"replaced": 10, "used_aliases": 10, "unmatched_placeholders_preserved": ["〈手机号99〉", "〈自定义关键词1〉"]})
    check("浏览器实际资源来源仅为本机回环地址", restore["originCheck"]["resourceOrigins"] == ["http://127.0.0.1:8792"], restore["originCheck"])

    result = {
        "ok": True,
        "projectId": project_id,
        "exportId": export_id,
        "checksPassed": len(checks),
        "checks": checks,
        "artifacts": {
            "docx": {"name": redacted_docx.name, "sha256": sha256(redacted_docx), "bytes": redacted_docx.stat().st_size},
            "xlsx": {"name": redacted_xlsx.name, "sha256": sha256(redacted_xlsx), "bytes": redacted_xlsx.stat().st_size},
            "aliasMap": {"name": mapping_path.name, "sha256": sha256(mapping_path), "bytes": mapping_path.stat().st_size},
        },
    }
    report = args.report or artifacts / "verification.json"
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for entry in checks:
        print(f"PASS  {entry['check']}")
    print(f"INDEPENDENT_ACCEPTANCE_OK  {len(checks)} checks; report: {report}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        raise SystemExit(main())
    except AssertionError as error:
        print(f"ACCEPTANCE_FAILED  {error}")
        raise SystemExit(1)
