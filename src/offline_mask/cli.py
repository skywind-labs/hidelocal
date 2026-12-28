"""本地离线批处理 CLI：直接调用 VaultStore，不启动网络服务、不访问外网。

示例：
  python -m offline_mask.cli mask .\\incoming --out .\\out --keywords-file .\\keywords.txt
  python -m offline_mask.cli restore prj_xxx --input reply.txt --output restored.txt
  python -m offline_mask.cli audit --limit 30 --json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

from .domain.errors import AppError
from .engines import DocxEngine, PdfEngine, PptxEngine, TextEngine, XlsxEngine
from .vault.restore_files import restore_file
from .vault.store import VaultStore

INPUT_FORMATS = {"pdf", "docx", "xlsx", "txt", "md", "csv", "png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp", "gif", "doc", "rtf", "xls", "ppt", "pptx"}
ENGINES = {
    "pdf": PdfEngine(), "docx": DocxEngine(), "xlsx": XlsxEngine(), "pptx": PptxEngine(),
    "txt": TextEngine("txt"), "md": TextEngine("md"), "csv": TextEngine("csv"),
}


def _emit(payload, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload)


def _default_data() -> Path:
    return Path(os.environ.get("OFFLINE_MASK_CLI_DATA", Path.cwd() / "data" / "cli-vault")).resolve()


def _read_keywords(args) -> list[str]:
    tokens: list[str] = []
    for item in args.keyword or []:
        tokens.extend(_split_keywords(item))
    for name in args.keywords_file or []:
        content = Path(name).read_text(encoding="utf-8-sig")
        for line in content.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                tokens.extend(_split_keywords(line))
    return list(dict.fromkeys(t.strip() for t in tokens if t.strip()))


def _split_keywords(text: str) -> list[str]:
    return [t.strip() for t in re.split(r"[,，、;；\n]+", text) if t.strip()]


def _collect_inputs(items: list[str], recursive: bool = True) -> list[Path]:
    found: list[Path] = []
    for raw in items:
        path = Path(raw).expanduser().resolve()
        if path.is_file():
            found.append(path)
        elif path.is_dir():
            iterator = path.rglob("*") if recursive else path.glob("*")
            found.extend(sorted(p for p in iterator if p.is_file() and p.suffix.lower().lstrip(".") in INPUT_FORMATS
                                and not any(part.startswith(".") for part in p.relative_to(path).parts)))
        else:
            found.append(path)
    return list(dict.fromkeys(found))


def cmd_mask(args) -> int:
    store = VaultStore(Path(args.data_dir).expanduser().resolve())
    paths = _collect_inputs(args.inputs, not args.no_recursive)
    keywords = _read_keywords(args)
    out = Path(args.out).expanduser().resolve() if args.out else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    name = args.name or f"CLI-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    project = store.create_project(name=name)
    if keywords:
        store.set_keywords(project.id, keywords)
    results: list[dict] = []
    roots = [Path(p).expanduser().resolve() for p in args.inputs if Path(p).expanduser().is_dir()]
    try:
        for index, path in enumerate(paths, 1):
            item = {"path": str(path), "name": path.name, "state": "pending", "hits": 0}
            start = time.perf_counter()
            try:
                if not path.is_file():
                    raise AppError("输入文件不存在", code="INPUT_MISSING", status_code=404)
                fmt = path.suffix.lower().lstrip(".")
                if fmt not in INPUT_FORMATS:
                    raise AppError(f"暂不支持 .{fmt}；请先另存为 PDF/DOCX/XLSX/TXT/MD/CSV（或旧版 DOC/RTF/XLS/PPT/PPTX）", code="UNSUPPORTED_FORMAT", status_code=415)
                rel = path.name
                for root in roots:
                    try:
                        rel = path.relative_to(root).as_posix()
                        break
                    except ValueError:
                        continue
                incoming = store.runtime_dir / project.id / ".incoming-cli"
                incoming.mkdir(parents=True, exist_ok=True)
                temp = incoming / f"{index:04d}-{path.name}"
                shutil.copy2(path, temp)
                added = store.add_record(project.id, temp_path=temp, original_name=path.name, fmt=fmt, relative_path=rel)
                record = store.get(project.id).records[added["recordId"]]
                item.update(state="duplicate" if added.get("duplicate") else "done", recordId=record.id,
                            format=record.format, hits=len(record.hits), warnings=list(record.warnings))
            except Exception as exc:  # 批处理单个失败不阻断其他文件
                item.update(state="failed", error=getattr(exc, "message", None) or str(exc))
            item["seconds"] = round(time.perf_counter() - start, 2)
            results.append(item)
            if not args.json:
                mark = {"done": "OK", "duplicate": "SKIP", "failed": "FAIL"}[item["state"]]
                print(f"[{index}/{len(paths)}] {mark} {item['name']} · {item['hits']} hits · {item['seconds']}s"
                      + (f" · {item.get('error')}" if item.get("error") else ""), file=sys.stderr)
        summary: dict = {
            "projectId": project.id, "name": name, "total": len(paths),
            "done": sum(r["state"] in ("done", "duplicate") for r in results),
            "failed": sum(r["state"] == "failed" for r in results),
            "hits": sum(r["hits"] for r in results), "keywords": len(keywords), "items": results,
        }
        if any(r["state"] == "done" for r in results):
            exported = store.export(project.id)
            summary.update(exportId=exported["exportId"], entityCount=exported["entityCount"],
                           out=str(out) if out else None, vaultExportDirectory=exported["directory"])
            if out:
                documents = out / "documents"
                private = out / "private"
                documents.mkdir(parents=True, exist_ok=True)
                private.mkdir(parents=True, exist_ok=True)
                source_root = Path(exported["redactedDirectory"]).resolve()
                for exported_file in exported["files"]:
                    src = (source_root / exported_file["relativePath"]).resolve()
                    if source_root not in src.parents:
                        raise AppError("导出相对路径越界", code="INVALID_PATH", status_code=400)
                    target = (documents / exported_file["relativePath"]).resolve()
                    if documents.resolve() not in target.parents:
                        raise AppError("导出相对路径越界", code="INVALID_PATH", status_code=400)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, target)
                shutil.copy2(exported["mappingPath"], private / "代号映射.json")
                shutil.copy2(exported["manifestPath"], private / "导出回执.json")
                summary["warnings"] = exported.get("warnings", [])
            summary["auditCount"] = len(store.audit_tail(1000))
        if out:
            (out / "batch-report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _emit(summary, args.json)
        return 0 if summary["failed"] == 0 else 1
    finally:
        store.close()


def _decode_text(data: bytes) -> tuple[str, str]:
    encodings = ["utf-8-sig", "gb18030"]
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings.insert(0, "utf-16")
    for encoding in encodings:
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise AppError("文本需为 UTF-8、带 BOM 的 UTF-16 或 GB18030；请转存为 UTF-8 后重试", code="INVALID_ENCODING", status_code=422)


def cmd_restore(args) -> int:
    store = VaultStore(Path(args.data_dir).expanduser().resolve())
    try:
        if args.input:
            raw, encoding = _decode_text(Path(args.input).read_bytes())
        else:
            raw, encoding = (args.text or ""), "cli"
        if not raw:
            raise AppError("待还原文本为空", code="EMPTY_TEXT", status_code=422)
        result = store.restore(args.project_id, raw, export_id=args.export_id)
        out = Path(args.output).expanduser().resolve() if args.output else None
        if out:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(result["text"], encoding=args.encoding, newline="")
        meta = {"projectId": args.project_id, "exportId": result["exportId"], "chars": len(raw),
                "replaced": result["replaced"], "usedAliases": result["usedAliases"],
                "inputEncoding": encoding, "output": str(out) if out else "stdout"}
        if args.json:
            _emit({**meta, "text": result["text"]}, True)
        else:
            print(json.dumps(meta, ensure_ascii=False), file=sys.stderr)
            if not out:
                sys.stdout.write(result["text"])
        return 0
    finally:
        store.close()


def cmd_restore_file(args) -> int:
    store = VaultStore(Path(args.data_dir).expanduser().resolve())
    try:
        path = Path(args.input).expanduser().resolve()
        project = store.get(args.project_id)
        target_export = args.export_id or project.last_export_id
        if not target_export or target_export not in project.exports:
            raise AppError("请先导出并指定有效的 export id", code="NO_EXPORT", status_code=409)
        export = project.exports[target_export]
        candidates = [f for f in export.files if Path(f.relative_path).name == path.name]
        record_id = args.record_id or (candidates[0].record_id if len(candidates) == 1 else None)
        if not record_id:
            ids = ", ".join(f"{f.record_id}={f.name}" for f in export.files)
            raise AppError(f"请用 --record-id 指定文件；该导出包含：{ids}", code="RECORD_REQUIRED", status_code=422)
        fmt = path.suffix.lower().lstrip(".")
        with store._lock:
            result = restore_file(project, export_id=target_export, record_id=record_id, redacted_path=path, fmt=fmt)
            store._audit("file.restored", projectId=args.project_id, exportId=target_export, recordId=record_id,
                         format=fmt, bytes=len(result["data"]), replaced=result["replaced"])
        out = Path(args.output).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(result["data"])
        _emit({"projectId": args.project_id, "exportId": target_export, "recordId": record_id,
               "replaced": result["replaced"], "usedAliases": result["usedAliases"], "output": str(out)}, args.json)
        return 0
    finally:
        store.close()


def cmd_projects(args) -> int:
    store = VaultStore(Path(args.data_dir).expanduser().resolve())
    try:
        rows = []
        for pid, project in store.projects.items():
            rows.append({"projectId": pid, "name": project.name, "revision": project.revision,
                         "records": len(project.records), "keywords": len(project.keywords),
                         "files": [{"recordId": r.id, "name": r.name, "format": r.format} for r in project.records.values()]})
        _emit(rows if args.json else "\n".join(f"{r['projectId']}  rev{r['revision']}  {r['records']} files  {r['name']}" for r in rows) or "(空)", args.json)
        return 0
    finally:
        store.close()


def cmd_audit(args) -> int:
    store = VaultStore(Path(args.data_dir).expanduser().resolve())
    try:
        rows = store.audit_tail(args.limit)
        _emit(rows if args.json else "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) or "(空)", args.json)
        return 0
    finally:
        store.close()


def _read_ruleset_file(name: str):
    try:
        payload = json.loads(Path(name).expanduser().read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AppError("规则包不是有效的 UTF-8 JSON 文件", code="INVALID_RULESET", status_code=422) from exc
    return payload


def _rules_import_result(project) -> dict:
    from .domain.ruleset import rule_history_payload, rules_meta_payload

    return {
        "projectId": project.id,
        "ruleVersion": int(getattr(project, "rule_version", 0)),
        "rulesMeta": rules_meta_payload(project),
        "history": rule_history_payload(project),
    }


def cmd_rules_export(args) -> int:
    store = VaultStore(Path(args.data_dir).expanduser().resolve())
    try:
        payload = store.export_ruleset(
            args.project_id, ruleset_id=args.ruleset_id, version=args.version,
            display_name=args.name, description=args.description or "",
        )
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            out = Path(args.output).expanduser().resolve()
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            _emit({"output": str(out), "rulesetId": payload["ruleset_id"], "version": payload["version"],
                   "checksum": payload["checksum"], "ruleCount": len(payload["rules"])}, True)
        else:
            sys.stdout.write(text)
        return 0
    finally:
        store.close()


def cmd_rules_preview(args) -> int:
    store = VaultStore(Path(args.data_dir).expanduser().resolve())
    try:
        raw = _read_ruleset_file(args.input)
        preview = store.preview_ruleset_import(args.project_id, raw, args.mode)
        _emit(preview, True)
        return 0 if preview["canApply"] else 2
    finally:
        store.close()


def cmd_rules_import(args) -> int:
    store = VaultStore(Path(args.data_dir).expanduser().resolve())
    try:
        raw = _read_ruleset_file(args.input)
        project = store.import_ruleset(
            args.project_id, raw, mode=args.mode,
            expected_checksum=args.expected_checksum, expected_version=args.expected_version,
        )
        _emit(_rules_import_result(project), True)
        return 0
    finally:
        store.close()


def cmd_rules_history(args) -> int:
    from .domain.ruleset import rule_history_payload

    store = VaultStore(Path(args.data_dir).expanduser().resolve())
    try:
        _emit(rule_history_payload(store.get(args.project_id)), True)
        return 0
    finally:
        store.close()


def cmd_rules_rollback(args) -> int:
    store = VaultStore(Path(args.data_dir).expanduser().resolve())
    try:
        project = store.rollback_rules(args.project_id, args.target_version)
        _emit(_rules_import_result(project), True)
        return 0
    finally:
        store.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="docmask", description="隐文·本地离线文档脱敏 CLI（不联网）")
    parser.add_argument("--data-dir", default=str(_default_data()), help="本地加密仓库目录；默认 data/cli-vault")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("mask", aliases=["scan", "batch"], help="导入并脱敏一个或多个文件/目录（自动采用全部识别项）")
    p.add_argument("inputs", nargs="+")
    p.add_argument("--out", "-o", help="复制脱敏副本、私有映射和批处理报告到此目录")
    p.add_argument("--keywords-file", action="append", help="关键词文件：UTF-8，一行或多词（逗号/顿号/分号分隔）")
    p.add_argument("--keyword", "-k", action="append")
    p.add_argument("--name")
    p.add_argument("--no-recursive", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_mask)

    p = sub.add_parser("restore", help="还原外部 AI 文本（stdin、--text 或 --input 文件）")
    p.add_argument("project_id")
    p.add_argument("--export-id")
    p.add_argument("--input")
    p.add_argument("--text")
    p.add_argument("--output", "-o")
    p.add_argument("--encoding", choices=["utf-8", "gb18030"], default="utf-8")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("restore-file", help="按选定导出映射还原 TXT/MD/CSV/DOCX/XLSX/PPTX 文件")
    p.add_argument("project_id")
    p.add_argument("--input", required=True)
    p.add_argument("--output", "-o", required=True)
    p.add_argument("--export-id")
    p.add_argument("--record-id")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_restore_file)

    p = sub.add_parser("projects", aliases=["list"], help="列出本地项目与文件标识")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_projects)

    p = sub.add_parser("audit", help="查看本地操作审计日志（仅元数据）")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_audit)

    rules = sub.add_parser("rules", help="导出、预览导入、导入、历史与回滚离线规则包")
    rules_sub = rules.add_subparsers(dest="rules_command", required=True)
    rp = rules_sub.add_parser("export", help="导出当前项目的自定义规则包 JSON")
    rp.add_argument("project_id")
    rp.add_argument("--ruleset-id")
    rp.add_argument("--version", help="语义化版本，默认 1.0.0")
    rp.add_argument("--name", help="规则包显示名，默认项目名")
    rp.add_argument("--description", default="")
    rp.add_argument("--output", "-o")
    rp.set_defaults(func=cmd_rules_export)
    rp = rules_sub.add_parser("preview", help="只读预览规则包变更与命中数量差异（不修改项目）")
    rp.add_argument("project_id")
    rp.add_argument("--input", required=True)
    rp.add_argument("--mode", choices=["merge", "replace"], default="merge")
    rp.set_defaults(func=cmd_rules_preview)
    rp = rules_sub.add_parser("import", help="校验并导入规则包，保存新的规则版本")
    rp.add_argument("project_id")
    rp.add_argument("--input", required=True)
    rp.add_argument("--mode", choices=["merge", "replace"], default="merge")
    rp.add_argument("--expected-checksum")
    rp.add_argument("--expected-version")
    rp.set_defaults(func=cmd_rules_import)
    rp = rules_sub.add_parser("history", help="查看规则版本历史（不含命中原值）")
    rp.add_argument("project_id")
    rp.set_defaults(func=cmd_rules_history)
    rp = rules_sub.add_parser("rollback", help="恢复到指定历史规则快照并生成新的递增版本")
    rp.add_argument("project_id")
    rp.add_argument("--to", dest="target_version", type=int, required=True)
    rp.set_defaults(func=cmd_rules_rollback)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except AppError as exc:
        print(json.dumps({"ok": False, "code": exc.code, "message": exc.message}, ensure_ascii=False), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
