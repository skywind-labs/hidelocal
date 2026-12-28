"""仅记录操作元数据的本地 JSONL 审计日志；绝不写入原文、别名或还原文本。"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

_LOCK = threading.Lock()
_MAX_TEXT = 160


def _safe(value):
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value[: _MAX_TEXT] if isinstance(value, str) else value
    if isinstance(value, (list, tuple)):
        return [_safe(v) for v in value[:32]]
    if isinstance(value, dict):
        return {str(k): _safe(v) for k, v in list(value.items())[:24]}
    return str(value)[:_MAX_TEXT]


def append_audit(data_dir: Path, action: str, **fields) -> None:
    """追加一条本地事件。审计写入失败不会破坏脱敏业务，也不输出敏感值。"""
    record = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "action": action, **_safe(fields)}
    path = Path(data_dir) / "audit.jsonl"
    try:
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        with _LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
    except (OSError, TypeError, ValueError):
        return


def read_audit(data_dir: Path, limit: int = 100) -> list[dict]:
    path = Path(data_dir) / "audit.jsonl"
    if not path.is_file():
        return []
    rows: list[dict] = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    rows.append(item)
    except OSError:
        return []
    return rows[-max(1, min(int(limit), 1000)):]
