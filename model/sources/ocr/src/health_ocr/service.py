from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import secrets
import shutil
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from health_ocr.audit import PrivacySafeAuditLogger
from health_ocr.health_model_adapter import AdapterError, to_health_model_input
from health_ocr.image_io import decode_image, sniff_kind, validate_upload_size
from health_ocr.image_quality import assess_image_quality
from health_ocr.indicator_extractor import extract_indicators
from health_ocr.layout_analysis import analyze_layout
from health_ocr.ocr_engine import OCRBackendUnavailable, OCREngine
from health_ocr.pdf_io import render_pdf
from health_ocr.preprocessing import PREPROCESSING_VERSION, prepare_page
from health_ocr.schemas import (
    ConfirmationRequest,
    ConfirmedDocument,
    ConfirmedIndicator,
    DocumentStatus,
    HealthModelInput,
    OCRAnalyzeResponse,
    OCRDocumentResult,
    Provenance,
)
from health_ocr.unit_normalizer import normalize_unit
from health_ocr.validators import load_indicator_dictionary, validate_confirmed_value

ROOT = Path(__file__).resolve().parents[2]
ENCRYPTED_RECORD_MAGIC = b"HOCR-AESGCM-v1\0"
MAX_ENCRYPTED_RECORD_BYTES = 5 * 1024 * 1024


class ServiceError(RuntimeError):
    def __init__(self, code: str, *, retryable: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def key_rotation_lock_path(task_root: Path) -> Path:
    resolved = task_root.resolve()
    return resolved.parent / f".{resolved.name}.key-rotation.lock"


def _atomic_encrypted_json(
    path: Path,
    payload: dict[str, Any],
    *,
    key: bytes,
    associated_data: bytes,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    plaintext = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    nonce = secrets.token_bytes(12)
    encrypted = ENCRYPTED_RECORD_MAGIC + nonce + AESGCM(key).encrypt(
        nonce, plaintext, associated_data
    )
    try:
        with temporary.open("wb") as stream:
            stream.write(encrypted)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def _decrypt_json(path: Path, *, key: bytes, associated_data: bytes) -> dict[str, Any]:
    encrypted = path.read_bytes()
    prefix_length = len(ENCRYPTED_RECORD_MAGIC)
    if (
        len(encrypted) <= prefix_length + 12
        or len(encrypted) > MAX_ENCRYPTED_RECORD_BYTES
        or not encrypted.startswith(ENCRYPTED_RECORD_MAGIC)
    ):
        raise ValueError("invalid_encrypted_task_record")
    nonce = encrypted[prefix_length : prefix_length + 12]
    ciphertext = encrypted[prefix_length + 12 :]
    plaintext = AESGCM(key).decrypt(nonce, ciphertext, associated_data)
    payload = json.loads(plaintext)
    if not isinstance(payload, dict):
        raise ValueError("invalid_encrypted_task_payload")
    return payload


def _configured_data_key(explicit_key: bytes | None) -> tuple[bytes, bool]:
    if explicit_key is not None:
        if len(explicit_key) != 32:
            raise ValueError("data_key_must_be_32_bytes")
        return explicit_key, True
    encoded = os.getenv("HEALTH_OCR_DATA_KEY", "")
    if not encoded or encoded.startswith("replace-with-"):
        return secrets.token_bytes(32), False
    try:
        key = base64.b64decode(encoded, altchars=b"-_", validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("HEALTH_OCR_DATA_KEY_must_be_base64url") from exc
    if len(key) != 32:
        raise ValueError("HEALTH_OCR_DATA_KEY_must_decode_to_32_bytes")
    return key, True


@dataclass(frozen=True)
class ServiceConfig:
    allowed_extensions: tuple[str, ...]
    maximum_bytes: int
    maximum_pixels: int
    maximum_pdf_pages: int
    minimum_width: int
    minimum_height: int
    blur_variance_floor: float
    dark_mean_floor: float
    overexposed_fraction_ceiling: float
    clipped_fraction_ceiling: float
    possible_occlusion_area_fraction_floor: float
    possible_glare_area_fraction_floor: float
    possible_glare_area_fraction_ceiling: float
    colored_markup_fraction_floor: float
    temporary_file_ttl_seconds: int

    @classmethod
    def load(cls) -> ServiceConfig:
        supported = json.loads(
            (ROOT / "configs" / "supported_documents.json").read_text(encoding="utf-8")
        )
        preprocessing = yaml.safe_load(
            (ROOT / "configs" / "preprocessing.yaml").read_text(encoding="utf-8")
        )
        privacy = json.loads(
            (ROOT / "configs" / "privacy_config.json").read_text(encoding="utf-8")
        )
        return cls(
            allowed_extensions=tuple(str(value).lower() for value in supported["extensions"]),
            maximum_bytes=int(supported["max_upload_bytes"]),
            maximum_pixels=int(supported["max_image_pixels"]),
            maximum_pdf_pages=int(supported["max_pdf_pages"]),
            minimum_width=int(preprocessing["min_width"]),
            minimum_height=int(preprocessing["min_height"]),
            blur_variance_floor=float(preprocessing["quality"]["blur_variance_floor"]),
            dark_mean_floor=float(preprocessing["quality"]["dark_mean_floor"]),
            overexposed_fraction_ceiling=float(
                preprocessing["quality"]["overexposed_fraction_ceiling"]
            ),
            clipped_fraction_ceiling=float(
                preprocessing["quality"]["clipped_fraction_ceiling"]
            ),
            possible_occlusion_area_fraction_floor=float(
                preprocessing["quality"]["possible_occlusion_area_fraction_floor"]
            ),
            possible_glare_area_fraction_floor=float(
                preprocessing["quality"]["possible_glare_area_fraction_floor"]
            ),
            possible_glare_area_fraction_ceiling=float(
                preprocessing["quality"]["possible_glare_area_fraction_ceiling"]
            ),
            colored_markup_fraction_floor=float(
                preprocessing["quality"]["colored_markup_fraction_floor"]
            ),
            temporary_file_ttl_seconds=int(privacy["temporary_file_ttl_seconds"]),
        )


class OCRService:
    def __init__(
        self,
        engine: OCREngine,
        *,
        task_root: Path | None = None,
        audit_path: Path | None = None,
        data_key: bytes | None = None,
    ) -> None:
        self.engine = engine
        self.config = ServiceConfig.load()
        self.task_root = (task_root or ROOT / "runtime" / "tasks").resolve()
        if key_rotation_lock_path(self.task_root).exists():
            raise ServiceError("task_key_rotation_in_progress", retryable=True)
        self.task_root.mkdir(parents=True, exist_ok=True)
        self.audit = PrivacySafeAuditLogger(audit_path or ROOT / "logs" / "audit.jsonl")
        self._lock = threading.RLock()
        self._data_key, self.persistent_data_key_configured = _configured_data_key(data_key)
        self.cleanup_expired_tasks()

    def _task_directory(self, task_id: str) -> Path:
        if len(task_id) != 32 or any(
            character not in "0123456789abcdef" for character in task_id
        ):
            raise ServiceError("invalid_task_id")
        candidate = (self.task_root / task_id).resolve()
        if candidate.parent != self.task_root:
            raise ServiceError("invalid_task_path")
        return candidate

    def _verify_task_access(self, task_id: str, task_access_token: str) -> None:
        directory = self._task_directory(task_id)
        path = directory / "access.enc"
        candidate_digest = hashlib.sha256(task_access_token.encode("utf-8")).hexdigest()
        if not path.is_file():
            raise ServiceError("task_access_denied")
        try:
            payload = _decrypt_json(
                path,
                key=self._data_key,
                associated_data=f"health-ocr:v1:{task_id}:access".encode(),
            )
            expected_digest = payload.get("task_access_token_sha256")
            if not isinstance(expected_digest, str) or not hmac.compare_digest(
                candidate_digest, expected_digest
            ):
                raise ServiceError("task_access_denied")
        except ServiceError:
            raise
        except (OSError, ValueError, InvalidTag) as exc:
            raise ServiceError("task_access_denied") from exc

    def _load_unconfirmed(
        self, task_id: str, *, task_access_token: str
    ) -> OCRDocumentResult:
        self.cleanup_expired_tasks()
        self._verify_task_access(task_id, task_access_token)
        path = self._task_directory(task_id) / "result.enc"
        if not path.is_file():
            raise ServiceError("task_not_found")
        try:
            payload = _decrypt_json(
                path,
                key=self._data_key,
                associated_data=f"health-ocr:v1:{task_id}:result".encode(),
            )
            return OCRDocumentResult.model_validate(payload)
        except (OSError, ValueError, InvalidTag) as exc:
            raise ServiceError("task_result_corrupt") from exc

    def cleanup_expired_tasks(self, *, now: float | None = None) -> int:
        if key_rotation_lock_path(self.task_root).exists():
            raise ServiceError("task_key_rotation_in_progress", retryable=True)
        cutoff = (time.time() if now is None else now) - self.config.temporary_file_ttl_seconds
        expired: list[tuple[str, Path]] = []
        with self._lock:
            for directory in self.task_root.iterdir():
                task_id = directory.name
                if (
                    not directory.is_dir()
                    or len(task_id) != 32
                    or any(character not in "0123456789abcdef" for character in task_id)
                ):
                    continue
                try:
                    if directory.stat().st_mtime < cutoff:
                        expired.append((task_id, directory))
                except OSError as exc:
                    raise ServiceError("task_retention_scan_failed", retryable=True) from exc
            for task_id, directory in expired:
                try:
                    shutil.rmtree(directory)
                    self.audit.record("ocr_task_expired_deleted", task_id=task_id)
                except OSError as exc:
                    raise ServiceError("task_retention_cleanup_failed", retryable=True) from exc
        return len(expired)

    def analyze_bytes(
        self,
        data: bytes,
        *,
        original_filename: str | None,
        declared_content_type: str | None,
        synthetic_engineering_only: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> OCRAnalyzeResponse:
        self.cleanup_expired_tasks()
        if original_filename:
            if len(original_filename) > 255:
                raise ServiceError("filename_too_long")
            suffix = Path(original_filename).suffix.lower()
            if suffix not in self.config.allowed_extensions:
                raise ServiceError("unsupported_file_extension")
        validate_upload_size(data, maximum_bytes=self.config.maximum_bytes)
        kind = sniff_kind(data)
        expected_content_types = {
            "png": {"image/png", None, "application/octet-stream"},
            "jpeg": {"image/jpeg", None, "application/octet-stream"},
            "pdf": {"application/pdf", None, "application/octet-stream"},
        }
        if declared_content_type not in expected_content_types[kind]:
            raise ServiceError("declared_content_type_mismatch")
        if kind == "pdf":
            safe_pdf = render_pdf(
                data,
                maximum_pages=self.config.maximum_pdf_pages,
                maximum_pixels_per_page=self.config.maximum_pixels,
            )
            pages = safe_pdf.pages
        else:
            pages = [decode_image(data, maximum_pixels=self.config.maximum_pixels).image]

        task_id = uuid.uuid4().hex
        task_directory = self._task_directory(task_id)
        source_hash = _sha256_bytes(data)
        _, dictionary_hash = load_indicator_dictionary()
        provenance = Provenance(
            source_sha256=source_hash,
            ocr_engine=self.engine.name,
            ocr_engine_version=self.engine.version,
            preprocessing_version=PREPROCESSING_VERSION,
            dictionary_sha256=dictionary_hash,
            synthetic_engineering_only=(
                synthetic_engineering_only or self.engine.synthetic_engineering_only
            ),
        )
        all_lines = []
        warnings: list[str] = []
        manual_processing_required = False
        try:
            for page_number, image in enumerate(pages, start=1):
                if cancel_event is not None and cancel_event.is_set():
                    raise ServiceError("ocr_request_cancelled", retryable=True)
                quality = assess_image_quality(
                    image,
                    minimum_width=self.config.minimum_width,
                    minimum_height=self.config.minimum_height,
                    blur_variance_floor=self.config.blur_variance_floor,
                    dark_mean_floor=self.config.dark_mean_floor,
                    overexposed_fraction_ceiling=self.config.overexposed_fraction_ceiling,
                    clipped_fraction_ceiling=self.config.clipped_fraction_ceiling,
                    possible_occlusion_area_fraction_floor=(
                        self.config.possible_occlusion_area_fraction_floor
                    ),
                    possible_glare_area_fraction_floor=(
                        self.config.possible_glare_area_fraction_floor
                    ),
                    possible_glare_area_fraction_ceiling=(
                        self.config.possible_glare_area_fraction_ceiling
                    ),
                    colored_markup_fraction_floor=self.config.colored_markup_fraction_floor,
                )
                warnings.extend(quality.warnings)
                if quality.status == "MANUAL_PROCESSING_REQUIRED":
                    manual_processing_required = True
                prepared = prepare_page(image)
                warnings.extend(prepared.warnings)
                all_lines.extend(
                    self.engine.recognize(prepared.image, page_number=page_number)
                )
        except OCRBackendUnavailable as exc:
            raise ServiceError("ocr_backend_unavailable", retryable=True) from exc
        layout = analyze_layout(all_lines)
        warnings.extend(layout.warnings)
        indicators = extract_indicators(layout.ordered_lines, provenance)
        if not indicators:
            warnings.append("no_supported_indicators_detected")
        status = DocumentStatus.MANUAL_PROCESSING_REQUIRED
        if indicators and not manual_processing_required:
            status = DocumentStatus.COMPLETED_REQUIRES_CONFIRMATION
        stored_result = OCRDocumentResult(
            task_id=task_id,
            status=status,
            report_type="physical_examination_laboratory_table",
            document_provenance=provenance,
            indicators=indicators,
            warnings=list(dict.fromkeys(warnings)),
        )
        task_access_token = secrets.token_urlsafe(32)
        result = OCRAnalyzeResponse(
            **stored_result.model_dump(mode="python"),
            task_access_token=task_access_token,
        )
        if cancel_event is not None and cancel_event.is_set():
            raise ServiceError("ocr_request_cancelled", retryable=True)
        with self._lock:
            try:
                task_directory.mkdir(parents=False, exist_ok=False)
                _atomic_encrypted_json(
                    task_directory / "result.enc",
                    stored_result.model_dump(mode="json"),
                    key=self._data_key,
                    associated_data=f"health-ocr:v1:{task_id}:result".encode(),
                )
                _atomic_encrypted_json(
                    task_directory / "access.enc",
                    {
                        "task_access_token_sha256": hashlib.sha256(
                            task_access_token.encode("utf-8")
                        ).hexdigest()
                    },
                    key=self._data_key,
                    associated_data=f"health-ocr:v1:{task_id}:access".encode(),
                )
                self.audit.record("ocr_task_created", task_id=task_id)
            except OSError as exc:
                if task_directory.is_dir():
                    shutil.rmtree(task_directory)
                raise ServiceError("local_storage_or_audit_write_failed", retryable=True) from exc
        return result

    def get_task(self, task_id: str, *, task_access_token: str) -> dict[str, Any]:
        self.cleanup_expired_tasks()
        self._verify_task_access(task_id, task_access_token)
        directory = self._task_directory(task_id)
        confirmed = directory / "confirmed.enc"
        record_kind = "confirmed" if confirmed.is_file() else "result"
        source = confirmed if confirmed.is_file() else directory / "result.enc"
        if not source.is_file():
            raise ServiceError("task_not_found")
        try:
            return _decrypt_json(
                source,
                key=self._data_key,
                associated_data=f"health-ocr:v1:{task_id}:{record_kind}".encode(),
            )
        except (OSError, ValueError, InvalidTag) as exc:
            raise ServiceError("task_result_corrupt") from exc

    def confirm(
        self,
        task_id: str,
        request: ConfirmationRequest,
        *,
        task_access_token: str,
    ) -> ConfirmedDocument:
        unconfirmed = self._load_unconfirmed(
            task_id, task_access_token=task_access_token
        )
        definitions, _ = load_indicator_dictionary()
        excluded = set(request.excluded_indicator_indexes)
        if len(excluded) != len(request.excluded_indicator_indexes):
            raise ServiceError("duplicate_excluded_indicator_index")
        if any(index >= len(unconfirmed.indicators) for index in excluded):
            raise ServiceError("excluded_indicator_index_out_of_range")
        seen_existing: set[int] = set()
        confirmed: list[ConfirmedIndicator] = []
        confirmed_at = datetime.now(UTC).isoformat()
        for item in request.confirmations:
            definition = definitions.get(item.standard_name)
            if definition is None:
                raise ServiceError("unsupported_indicator")
            normalized_unit, unit_warnings = normalize_unit(item.corrected_unit, definition)
            if unit_warnings and normalized_unit is None:
                raise ServiceError("unsupported_or_ambiguous_unit")
            assert normalized_unit is not None
            errors = validate_confirmed_value(definition, item.corrected_value, normalized_unit)
            if errors:
                raise ServiceError(errors[0])
            if item.indicator_index is not None:
                if item.indicator_index >= len(unconfirmed.indicators):
                    raise ServiceError("indicator_index_out_of_range")
                if item.indicator_index in excluded:
                    raise ServiceError("excluded_indicator_cannot_be_confirmed")
                if item.indicator_index in seen_existing:
                    raise ServiceError("duplicate_indicator_confirmation")
                original = unconfirmed.indicators[item.indicator_index]
                if original.standard_name != item.standard_name:
                    raise ServiceError("indicator_name_index_mismatch")
                seen_existing.add(item.indicator_index)
                original_payload = original.model_dump_json().encode("utf-8")
                provenance = original.provenance.model_copy(
                    update={
                        "human_modified": (
                            original.normalized_value != item.corrected_value
                            or original.normalized_unit != normalized_unit
                        ),
                        "original_indicator_sha256": hashlib.sha256(original_payload).hexdigest(),
                    }
                )
            else:
                provenance = unconfirmed.document_provenance.model_copy(
                    update={"human_modified": True}
                )
            confirmed.append(
                ConfirmedIndicator(
                    standard_name=item.standard_name,
                    normalized_value=item.corrected_value,
                    normalized_unit=normalized_unit,
                    confirmed=True,
                    confirmed_at=confirmed_at,
                    modification_source=item.modification_source,
                    provenance=provenance,
                )
            )
        required_existing = set(range(len(unconfirmed.indicators))) - excluded
        if seen_existing != required_existing:
            raise ServiceError("all_kept_indicators_must_be_explicitly_confirmed")
        result = ConfirmedDocument(
            schema_version="1.0.0",
            task_id=task_id,
            status="confirmed",
            indicators=confirmed,
        )
        with self._lock:
            target = self._task_directory(task_id) / "confirmed.enc"
            if target.exists():
                raise ServiceError("task_already_confirmed")
            try:
                _atomic_encrypted_json(
                    target,
                    result.model_dump(mode="json"),
                    key=self._data_key,
                    associated_data=f"health-ocr:v1:{task_id}:confirmed".encode(),
                )
                self.audit.record("ocr_task_confirmed", task_id=task_id)
            except OSError as exc:
                target.unlink(missing_ok=True)
                raise ServiceError("local_storage_or_audit_write_failed", retryable=True) from exc
        return result

    def prepare_health_model_input(
        self, task_id: str, *, task_access_token: str
    ) -> HealthModelInput:
        payload = self.get_task(task_id, task_access_token=task_access_token)
        try:
            confirmed = ConfirmedDocument.model_validate(payload)
        except ValueError as exc:
            raise ServiceError("task_not_confirmed") from exc
        try:
            result = HealthModelInput.model_validate(to_health_model_input(confirmed))
        except AdapterError as exc:
            raise ServiceError(f"health_model_adapter_{exc}") from exc
        try:
            self.audit.record("ocr_health_model_handoff_prepared", task_id=task_id)
        except OSError as exc:
            raise ServiceError("local_storage_or_audit_write_failed", retryable=True) from exc
        return result

    def delete_task(self, task_id: str, *, task_access_token: str) -> None:
        self.cleanup_expired_tasks()
        self._verify_task_access(task_id, task_access_token)
        directory = self._task_directory(task_id)
        if not directory.is_dir():
            raise ServiceError("task_not_found")
        with self._lock:
            resolved = directory.resolve()
            if resolved.parent != self.task_root:
                raise ServiceError("invalid_task_path")
            try:
                self.audit.record("ocr_task_delete_requested", task_id=task_id)
            except OSError as exc:
                raise ServiceError("local_storage_or_audit_write_failed", retryable=True) from exc
            shutil.rmtree(resolved)
        try:
            self.audit.record("ocr_task_deleted", task_id=task_id)
        except OSError as exc:
            raise ServiceError("task_deleted_but_final_audit_write_failed", retryable=True) from exc
