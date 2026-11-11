from __future__ import annotations

import json

import pytest

from health_ocr.audit import PrivacySafeAuditLogger
from health_ocr.privacy import (
    contains_health_value,
    detect_sensitive_categories,
    redact_sensitive_text,
)


def test_detects_and_redacts_direct_identifiers() -> None:
    text = "姓名：张三 身份证号 11010519491231002X 手机 13800138000"
    categories = detect_sensitive_categories(text)
    assert "identity_number" in categories
    assert "phone_number" in categories
    assert "name" in categories
    redacted = redact_sensitive_text(text)
    assert "张三" not in redacted
    assert "13800138000" not in redacted


def test_audit_logger_rejects_health_values_and_unapproved_fields(tmp_path) -> None:
    logger = PrivacySafeAuditLogger(tmp_path / "audit.log")
    with pytest.raises(ValueError, match="sensitive_or_health_value"):
        logger.record("ocr_done", error_code="空腹血糖 6.8 mmol/L")
    with pytest.raises(ValueError, match="audit_field_not_allowlisted"):
        logger.record("ocr_done", raw_text="secret")


def test_audit_logger_writes_only_allowlisted_metadata(tmp_path) -> None:
    path = tmp_path / "audit.log"
    logger = PrivacySafeAuditLogger(path)
    logger.record("upload_rejected", task_id="safe_task_01", error_code="corrupt_image")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["event_code"] == "upload_rejected"
    assert payload["task_id"] == "safe_task_01"
    assert set(payload) == {"timestamp", "event_code", "task_id", "error_code"}


def test_progress_percent_is_not_misclassified_as_health_value() -> None:
    assert contains_health_value("................................ [100%]") is False
    assert contains_health_value("download progress 42%") is False
    assert contains_health_value("HbA1c 6%") is True
    assert contains_health_value("result 6.8%") is True
    assert contains_health_value("hemoglobin 145 g/L") is True


def test_random_hex_task_id_is_not_misclassified_as_phone_number() -> None:
    task_id = "605b7cd7b0c14994926226f35e6409cf"
    assert detect_sensitive_categories(task_id) == []
