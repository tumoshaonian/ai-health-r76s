from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

OCR_SCHEMA_VERSION = "1.0.0"
API_VERSION = "1.0.0"

SafeIdentifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,80}$")]
TaskAccessToken = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]


class DocumentStatus(StrEnum):
    COMPLETED_REQUIRES_CONFIRMATION = "completed_requires_confirmation"
    CONFIRMED = "confirmed"
    MANUAL_PROCESSING_REQUIRED = "manual_processing_required"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"
    DELETED = "deleted"


class OCRLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=2000)
    confidence: float = Field(ge=0, le=1)
    source_page: int = Field(ge=1, le=100)
    source_box: list[float] = Field(default_factory=list, max_length=8)

    @field_validator("source_box")
    @classmethod
    def validate_box(cls, value: list[float]) -> list[float]:
        if len(value) not in {0, 4, 8}:
            raise ValueError("source_box must contain 0, 4, or 8 coordinates")
        return value


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    ocr_engine: str = Field(min_length=1, max_length=100)
    ocr_engine_version: str = Field(min_length=1, max_length=100)
    preprocessing_version: str = Field(min_length=1, max_length=100)
    dictionary_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    synthetic_engineering_only: bool
    human_modified: bool = False
    original_indicator_sha256: str | None = Field(
        default=None, pattern=r"^[a-f0-9]{64}$"
    )


class IndicatorResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    standard_name: SafeIdentifier
    display_name: str = Field(min_length=1, max_length=200)
    raw_text: str = Field(min_length=1, max_length=2000)
    raw_value: str | None = Field(default=None, max_length=100)
    normalized_value: float | None = None
    raw_unit: str | None = Field(default=None, max_length=100)
    normalized_unit: str | None = Field(default=None, max_length=100)
    reference_range_raw: str | None = Field(default=None, max_length=200)
    ocr_confidence: float = Field(ge=0, le=1)
    extraction_confidence: float = Field(ge=0, le=1)
    source_page: int = Field(ge=1, le=100)
    source_box: list[float] = Field(default_factory=list, max_length=8)
    warnings: list[SafeIdentifier] = Field(default_factory=list, max_length=50)
    requires_confirmation: bool = True
    confirmed: bool = False
    provenance: Provenance

    @field_validator("confirmed")
    @classmethod
    def no_implicit_confirmation(cls, value: bool) -> bool:
        if value:
            raise ValueError("OCR extraction cannot create confirmed indicators")
        return value


class OCRDocumentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0.0"] = OCR_SCHEMA_VERSION
    task_id: SafeIdentifier
    scope: Literal["local_ocr_unconfirmed"] = "local_ocr_unconfirmed"
    status: DocumentStatus
    report_type: str | None = Field(default=None, max_length=100)
    document_provenance: Provenance
    indicators: list[IndicatorResult] = Field(default_factory=list, max_length=500)
    warnings: list[SafeIdentifier] = Field(default_factory=list, max_length=100)
    requires_confirmation: bool = True
    confirmed: bool = False
    privacy_redacted_in_logs: bool = True
    clinical_diagnosis: Literal[False] = False
    disclaimer: str = (
        "OCR结果仅用于减少录入工作量；人工确认前不是最终健康数据，不构成医疗诊断，"
        "不能替代医生或医疗机构报告。"
    )


class OCRAnalyzeResponse(OCRDocumentResult):
    """Task result plus a capability returned only at creation time."""

    task_access_token: TaskAccessToken


class IndicatorConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    indicator_index: int | None = Field(default=None, ge=0, le=499)
    standard_name: SafeIdentifier
    corrected_value: float
    corrected_unit: str = Field(min_length=1, max_length=100)
    modification_source: Literal["user", "authorized_operator"]


class ConfirmationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0.0"]
    confirmations: list[IndicatorConfirmation] = Field(min_length=1, max_length=500)
    excluded_indicator_indexes: list[int] = Field(default_factory=list, max_length=500)
    confirm_all_listed: Literal[True]


class ConfirmedIndicator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    standard_name: SafeIdentifier
    normalized_value: float
    normalized_unit: str
    confirmed: Literal[True]
    confirmed_at: str
    modification_source: Literal["user", "authorized_operator"]
    provenance: Provenance


class ConfirmedDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0.0"]
    task_id: SafeIdentifier
    status: Literal["confirmed"]
    indicators: list[ConfirmedIndicator]
    clinical_diagnosis: Literal[False] = False


class HealthModelValueProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ocr_task_id: SafeIdentifier
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    dictionary_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    human_modified: bool
    confirmed_at: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1, max_length=100)
    source_indicator: SafeIdentifier


class HealthModelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0.0"]
    scope: Literal[
        "engineering_adapter_pending_health_model_product_schema_and_medical_approval"
    ]
    source: Literal["confirmed_local_examination_report_ocr_engineering_adapter"]
    confirmed: Literal[True]
    values: dict[SafeIdentifier, float]
    provenance: dict[SafeIdentifier, HealthModelValueProvenance]
    missing_values_are_omitted_not_zero: Literal[True]
    synthetic_engineering_only: bool
    health_model_product_schema_approved: Literal[False]
    medical_unit_conversion_approved: Literal[False]
    clinical_diagnosis: Literal[False] = False


class ErrorEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_version: Literal["1.0.0"] = API_VERSION
    error_code: SafeIdentifier
    message: str
    retryable: bool = False
