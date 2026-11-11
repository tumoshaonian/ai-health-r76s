from __future__ import annotations

import os
import shutil
import uuid
from collections.abc import Callable
from pathlib import Path

from cryptography.exceptions import InvalidTag

from health_ocr.audit import PrivacySafeAuditLogger
from health_ocr.service import (
    _atomic_encrypted_json,
    _decrypt_json,
    key_rotation_lock_path,
)

REQUIRED_RECORDS = {"result.enc", "access.enc"}
ALLOWED_RECORDS = REQUIRED_RECORDS | {"confirmed.enc"}


class KeyRotationError(RuntimeError):
    pass


def _record_kind(path: Path) -> str:
    return path.stem


def _validate_task_directory(directory: Path) -> list[Path]:
    task_id = directory.name
    if (
        directory.is_symlink()
        or not directory.is_dir()
        or len(task_id) != 32
        or any(character not in "0123456789abcdef" for character in task_id)
    ):
        raise KeyRotationError("unexpected_task_root_entry")
    entries = list(directory.iterdir())
    if any(entry.is_symlink() or not entry.is_file() for entry in entries):
        raise KeyRotationError("unexpected_task_directory_entry")
    names = {entry.name for entry in entries}
    if not REQUIRED_RECORDS.issubset(names) or not names.issubset(ALLOWED_RECORDS):
        raise KeyRotationError("unexpected_task_record_set")
    return sorted(entries)


def rotate_task_data_key(
    task_root: Path,
    *,
    old_key: bytes,
    new_key: bytes,
    audit_path: Path,
    _fault_hook: Callable[[str], None] | None = None,
) -> int:
    """Offline, same-volume task-key rotation with process-error rollback."""
    if len(old_key) != 32 or len(new_key) != 32:
        raise KeyRotationError("data_keys_must_be_32_bytes")
    if old_key == new_key:
        raise KeyRotationError("new_data_key_must_differ")
    root = task_root.resolve()
    if root.is_symlink() or not root.is_dir():
        raise KeyRotationError("task_root_missing_or_unsafe")
    lock = key_rotation_lock_path(root)
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise KeyRotationError("key_rotation_already_in_progress") from exc
    os.write(descriptor, str(os.getpid()).encode("ascii"))
    os.close(descriptor)

    operation_id = uuid.uuid4().hex
    stage = root.parent / f".{root.name}.rotate-{operation_id}"
    backup = root.parent / f".{root.name}.backup-{operation_id}"
    audit = PrivacySafeAuditLogger(audit_path)
    old_root_moved = False
    new_root_installed = False
    rotation_committed = False
    record_count = 0
    try:
        audit.record("ocr_task_key_rotation_started")
        stage.mkdir(parents=False, exist_ok=False)
        for directory in sorted(root.iterdir()):
            records = _validate_task_directory(directory)
            staged_directory = stage / directory.name
            staged_directory.mkdir(parents=False, exist_ok=False)
            source_stat = directory.stat()
            for source in records:
                kind = _record_kind(source)
                associated_data = (
                    f"health-ocr:v1:{directory.name}:{kind}".encode()
                )
                try:
                    payload = _decrypt_json(
                        source, key=old_key, associated_data=associated_data
                    )
                except (OSError, ValueError, InvalidTag) as exc:
                    raise KeyRotationError("old_key_or_task_record_invalid") from exc
                _atomic_encrypted_json(
                    staged_directory / source.name,
                    payload,
                    key=new_key,
                    associated_data=associated_data,
                )
                record_count += 1
            os.utime(
                staged_directory,
                ns=(source_stat.st_atime_ns, source_stat.st_mtime_ns),
            )
        if _fault_hook is not None:
            _fault_hook("staged")
        os.replace(root, backup)
        old_root_moved = True
        if _fault_hook is not None:
            _fault_hook("old_root_moved")
        os.replace(stage, root)
        new_root_installed = True
        for directory in sorted(root.iterdir()):
            for source in _validate_task_directory(directory):
                kind = _record_kind(source)
                _decrypt_json(
                    source,
                    key=new_key,
                    associated_data=f"health-ocr:v1:{directory.name}:{kind}".encode(),
                )
        if _fault_hook is not None:
            _fault_hook("new_root_verified")
        shutil.rmtree(backup)
        old_root_moved = False
        rotation_committed = True
        try:
            audit.record("ocr_task_key_rotation_completed")
        except OSError as exc:
            raise KeyRotationError("key_rotation_completed_audit_failed") from exc
        return record_count
    except Exception as exc:
        if rotation_committed:
            if isinstance(exc, KeyRotationError):
                raise
            raise KeyRotationError("key_rotation_completed_post_commit_failure") from exc
        try:
            if old_root_moved:
                if new_root_installed and root.is_dir():
                    shutil.rmtree(root)
                if backup.is_dir():
                    os.replace(backup, root)
                old_root_moved = False
            if stage.is_dir():
                shutil.rmtree(stage)
        except OSError as rollback_exc:
            raise KeyRotationError("key_rotation_rollback_failed") from rollback_exc
        try:
            audit.record("ocr_task_key_rotation_failed")
        except OSError as audit_exc:
            raise KeyRotationError("key_rotation_rolled_back_audit_failed") from audit_exc
        if isinstance(exc, KeyRotationError):
            raise
        raise KeyRotationError("key_rotation_failed_and_rolled_back") from exc
    finally:
        lock.unlink(missing_ok=True)
