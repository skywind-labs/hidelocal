"""本机加密项目仓库：DPAPI 包装主密钥，AES-256-GCM 加密每个项目快照。

原始文件只在导入/渲染的短窗口解密到进程工作区；落盘快照与原件封存均为密文。
这里的格式不宣称兼容任何第三方软件，也不把密钥写入项目明文目录。
"""
from __future__ import annotations

import base64
import io
import json
import os
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..domain.contracts import (
    CURRENT_DETECTION_REVISION,
    Entity,
    ExportFile,
    ExportRecord,
    Extraction,
    Hit,
    Project,
    Record,
    Unit,
    SUPPORTED_FORMATS,
)

if TYPE_CHECKING:
    from .store import VaultStore

AAD = b"offline-docmask/vault/project/v1"


class VaultCryptoError(RuntimeError):
    pass


def _win_protect(data: bytes) -> bytes:
    import win32crypt

    return win32crypt.CryptProtectData(data, "offline-docmask master key", None, None, None, 0)


def _win_unprotect(data: bytes) -> bytes:
    import win32crypt

    return win32crypt.CryptUnprotectData(data, None, None, None, 0)[1]


def _dpapi_available() -> bool:
    try:
        import win32crypt  # noqa: F401
        return os.name == "nt"
    except ImportError:
        return False


class VaultPersistence:
    def __init__(self, data_dir: Path):
        self.root = Path(data_dir).resolve() / "vault"
        self.projects_dir = self.root / "projects"
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self._master = self._load_or_create_master()

    def _key_file(self) -> Path:
        return self.root / "master.key"

    def _load_or_create_master(self) -> bytes:
        path = self._key_file()
        if path.exists():
            raw = path.read_bytes()
            if raw.startswith(b"DPAPI1\n"):
                return _win_unprotect(raw[7:])
            if raw.startswith(b"RAW1\n"):
                key = raw[5:]
                if len(key) != 32:
                    raise VaultCryptoError("Vault 主密钥文件损坏")
                return key
            raise VaultCryptoError("Vault 主密钥格式未知")
        key = AESGCM.generate_key(bit_length=256)
        if _dpapi_available():
            payload = b"DPAPI1\n" + _win_protect(key)
        else:
            payload = b"RAW1\n" + key
        tmp = path.with_suffix(".tmp")
        with open(tmp, "xb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
        return key

    def project_file(self, project_id: str) -> Path:
        return self.projects_dir / f"{project_id}.vault"

    # ---------------------------------------------------------------- snapshots
    @staticmethod
    def _record_json(record: Record) -> dict[str, Any]:
        return {
            "id": record.id,
            "name": record.name,
            "relative_path": record.relative_path,
            "format": record.format,
            "size": record.size,
            "sha256": record.sha256,
            "extraction": {
                "format": record.extraction.format,
                "adapter": record.extraction.adapter,
                "units": [
                    {"id": u.id, "kind": u.kind, "label": u.label, "text": u.text, "meta": dict(u.meta)}
                    for u in record.extraction.units
                ],
                "warnings": list(record.extraction.warnings),
                "coverage": dict(record.extraction.coverage),
            },
            "hits": [hit.__dict__.copy() for hit in record.hits.values()],
            "manual_ids": sorted(record.manual_ids),
            "warnings": list(record.warnings),
        }

    @staticmethod
    def _export_json(export: ExportRecord) -> dict[str, Any]:
        return {
            "id": export.id,
            "project_id": export.project_id,
            "created_at": export.created_at,
            "directory": str(export.directory),
            "redacted_dir": str(export.redacted_dir),
            "mapping_path": str(export.mapping_path),
            "manifest_path": str(export.manifest_path),
            "files": [
                {
                    "record_id": f.record_id,
                    "name": f.name,
                    "relative_path": f.relative_path,
                    "stored_path": str(f.stored_path),
                    "size": f.size,
                    "sha256": f.sha256,
                    "format": f.format,
                    "warnings": list(f.warnings),
                }
                for f in export.files
            ],
            "warnings": list(export.warnings),
            "mapping": export.mapping,
        }

    def save_project(self, project: Project) -> Path:
        assert project.runtime_dir is not None
        path = self.project_file(project.id)
        existing_sources: dict[str, bytes] = {}
        if path.exists():
            try:
                old = self._decrypt_zip(path, project.id)
                existing_sources = {n: old.read(n) for n in old.namelist() if n.startswith("sources/")}
            except Exception as exc:
                raise VaultCryptoError("已有项目密文无法解密，拒绝覆盖") from exc
        source_blobs: dict[str, bytes] = {}
        for rid, record in project.records.items():
            key = f"sources/{rid}"
            p = record.source_path
            if p.is_file():
                source_blobs[key] = p.read_bytes()
            elif key in existing_sources:
                source_blobs[key] = existing_sources[key]
            else:
                raise VaultCryptoError(f"项目原件封存缺失：{rid}")
        metadata = {
            "schema": "offline-docmask/vault/project/1",
            "id": project.id,
            "name": project.name,
            "created_at": project.created_at,
            "keywords": list(project.keywords),
            "entity_counter": project.entity_counter,
            "hit_counter": project.hit_counter,
            "label_counters": dict(project.label_counters),
            "last_export_id": project.last_export_id,
            "revision": project.revision,
            "index_key": base64.b64encode(project.index_key).decode("ascii"),
            "rules": getattr(project, "rules", {}),
            "rule_version": int(getattr(project, "rule_version", 0)),
            "rule_history": getattr(project, "rule_history", []),
            "ruleset_meta": getattr(project, "ruleset_meta", None),
            "detection_revision": int(getattr(project, "detection_revision", CURRENT_DETECTION_REVISION)),
            "mode_default": getattr(project, "mode_default", "alias"),
            "embedded_media_policy": getattr(project, "embedded_media_policy", "strip"),
            "category_selection": list(getattr(project, "category_selection", [])),
            "entities": [
                {
                    **e.__dict__,
                    "created_at": e.created_at,
                }
                for e in project.entities.values()
            ],
            "records": [self._record_json(r) for r in project.records.values()],
            "exports": [self._export_json(x) for x in project.exports.values()],
        }
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            zf.writestr("project.json", json.dumps(metadata, ensure_ascii=False, separators=(",", ":")))
            for name, blob in source_blobs.items():
                zf.writestr(name, blob)
        nonce = os.urandom(12)
        ciphertext = AESGCM(self._master).encrypt(nonce, buf.getvalue(), AAD + project.id.encode("ascii"))
        envelope = {
            "schema": "offline-docmask/vault/envelope/1",
            "projectId": project.id,
            "cipher": "AES-256-GCM",
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        tmp = self.projects_dir / f".{project.id}.{os.urandom(4).hex()}.tmp"
        try:
            with open(tmp, "xb") as handle:
                handle.write(json.dumps(envelope, separators=(",", ":")).encode("ascii"))
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        # 原件明文不驻留在持久工作区；导出时从密文快照按需解密。
        for record in project.records.values():
            try:
                record.source_path.unlink(missing_ok=True)
            except OSError:
                pass
        return path

    def _decrypt_zip(self, path: Path, expected_project_id: str) -> zipfile.ZipFile:
        envelope = json.loads(path.read_text(encoding="ascii"))
        if envelope.get("schema") != "offline-docmask/vault/envelope/1" or envelope.get("projectId") != expected_project_id:
            raise VaultCryptoError("项目密文信封标识不匹配")
        try:
            nonce = base64.b64decode(envelope["nonce"], validate=True)
            ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
            plain = AESGCM(self._master).decrypt(nonce, ciphertext, AAD + expected_project_id.encode("ascii"))
            archive = zipfile.ZipFile(io.BytesIO(plain), "r")
        except Exception as exc:
            raise VaultCryptoError("项目密文校验失败，可能被篡改或密钥已更换") from exc
        return archive

    def materialize_source(self, project: Project, record: Record) -> bool:
        archive = self._decrypt_zip(self.project_file(project.id), project.id)
        member = f"sources/{record.id}"
        try:
            blob = archive.read(member)
        except KeyError:
            return False
        record.source_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = record.source_path.with_suffix(record.source_path.suffix + ".tmp")
        tmp.write_bytes(blob)
        os.replace(tmp, record.source_path)
        try:
            os.chmod(record.source_path, 0o600)
        except OSError:
            pass
        return True

    def seal_sources(self, project: Project) -> None:
        for record in project.records.values():
            try:
                record.source_path.unlink(missing_ok=True)
            except OSError:
                pass

    def load_all(self) -> list[Project]:
        projects: list[Project] = []
        for path in sorted(self.projects_dir.glob("*.vault")):
            pid = path.stem
            if not path.stem.startswith("prj_"):
                continue
            try:
                archive = self._decrypt_zip(path, path.stem)
                meta = json.loads(archive.read("project.json").decode("utf-8"))
            except Exception as exc:
                raise VaultCryptoError(f"项目密文损坏：{pid}") from exc
            base = self.root.parent
            runtime = base / "runtime" / pid
            runtime.mkdir(parents=True, exist_ok=True)
            project = Project(
                id=meta["id"], name=meta["name"], created_at=meta["created_at"],
                keywords=list(meta.get("keywords", [])),
                entity_counter=int(meta.get("entity_counter", 0)),
                hit_counter=int(meta.get("hit_counter", 0)),
                label_counters={k: int(v) for k, v in meta.get("label_counters", {}).items()},
                last_export_id=meta.get("last_export_id"), revision=int(meta.get("revision", 0)),
                runtime_dir=runtime, index_key=base64.b64decode(meta.get("index_key", "")),
                detection_revision=int(meta.get("detection_revision", 0)),
            )
            project.rules = meta.get("rules", {}) if hasattr(project, "rules") else None  # type: ignore[attr-defined]
            project.rule_version = int(meta.get("rule_version", 0))
            project.rule_history = list(meta.get("rule_history", []))
            project.ruleset_meta = meta.get("ruleset_meta")
            project.mode_default = meta.get("mode_default", "alias") if hasattr(project, "mode_default") else None  # type: ignore[attr-defined]
            project.embedded_media_policy = meta.get("embedded_media_policy", "strip")
            if "category_selection" in meta:
                from ..domain.categories import normalize_category_selection
                project.category_selection = normalize_category_selection(meta.get("category_selection"))
            if project.embedded_media_policy not in {"strip", "redact"}:
                project.embedded_media_policy = "strip"
            if getattr(project, "rules", None) is None:
                try:
                    del project.rules  # type: ignore[attr-defined]
                except AttributeError:
                    pass
            if getattr(project, "mode_default", None) is None:
                try:
                    del project.mode_default  # type: ignore[attr-defined]
                except AttributeError:
                    pass
            for item in meta.get("entities", []):
                entity = Entity(**item)
                project.entities[entity.key] = entity
                project.entity_by_id[entity.entity_id] = entity.key
                project.alias_owner[entity.alias] = entity.key
            for item in meta.get("records", []):
                ext_item = item["extraction"]
                extraction = Extraction(
                    format=ext_item["format"], adapter=ext_item["adapter"],
                    units=[Unit(**u) for u in ext_item["units"]],
                    warnings=list(ext_item.get("warnings", [])), coverage=dict(ext_item.get("coverage", {})),
                )
                record = Record(
                    id=item["id"], name=item["name"], relative_path=item["relative_path"],
                    format=item["format"], size=item["size"], sha256=item["sha256"],
                    source_path=runtime / "sources" / item["id"] / f"source.{item['format']}",
                    extraction=extraction, warnings=list(item.get("warnings", [])),
                )
                for h in item.get("hits", []):
                    hit = Hit(**h)
                    record.hits[hit.id] = hit
                record.manual_ids = set(item.get("manual_ids", []))
                project.records[record.id] = record
            for item in meta.get("exports", []):
                files = [ExportFile(**f) for f in item.get("files", [])]
                export = ExportRecord(
                    id=item["id"], project_id=item["project_id"], created_at=item["created_at"],
                    directory=Path(item["directory"]), redacted_dir=Path(item["redacted_dir"]),
                    mapping_path=Path(item["mapping_path"]), manifest_path=Path(item["manifest_path"]),
                    files=files, warnings=list(item.get("warnings", [])), mapping=item.get("mapping", {}),
                )
                project.exports[export.id] = export
            projects.append(project)
        return projects
