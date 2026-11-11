from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from health_model.nhanes import LABELS

RK3568_SCHEMA_VERSION = "1.0.0"
RK3568_REPORT = "reports/rk3568_validation.json"
RK3568_APPROVAL = "docs/compliance/rk3568_validation_approval.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _finite(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def _sha256_value(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _file(root: Path, relative: Any, expected_hash: Any, allowed: Path) -> Path | None:
    if not isinstance(relative, str) or not relative or not isinstance(expected_hash, str):
        return None
    path = (root / relative).resolve()
    if allowed.resolve() not in path.parents or not path.is_file():
        return None
    return path if _sha256(path) == expected_hash else None


def verify_rk3568_validation(
    root: Path,
    report_path: Path,
    *,
    expected_scope: str,
    onnx_manifest_path: Path,
    onnx_manifest: dict[str, Any],
    selected_models: dict[str, str],
) -> dict[str, Any]:
    """Fail closed unless four real RK3568 measurements are hash-bound and approved."""

    root = root.resolve()
    errors: list[str] = []
    report_path = report_path.resolve()
    if report_path != (root / RK3568_REPORT).resolve() or not report_path.is_file():
        return {"status": "BLOCKED", "errors": ["RK3568 验证报告缺失或路径错误"]}
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"status": "BLOCKED", "errors": [f"RK3568 验证报告无法读取: {exc}"]}

    expected = {
        "schema_version": RK3568_SCHEMA_VERSION,
        "scope": expected_scope,
        "status": "PASS",
        "target_platform": "rk3568",
        "hardware_measured": True,
        "simulated": False,
        "candidate_only": True,
        "hardware_validation_complete": True,
        "product_model_complete": False,
        "selected_models": selected_models,
        "product_onnx_manifest": onnx_manifest_path.relative_to(root).as_posix(),
        "product_onnx_manifest_sha256": _sha256(onnx_manifest_path),
    }
    for field, value in expected.items():
        if report.get(field) != value:
            errors.append(f"RK3568 验证 {field} 绑定错误")

    approval = _file(
        root,
        report.get("approval"),
        report.get("approval_sha256"),
        root / "docs" / "compliance",
    )
    if report.get("approval") != RK3568_APPROVAL or approval is None:
        errors.append("RK3568 验收阈值批准缺失、越界或 hash 不匹配")
        approval_payload: dict[str, Any] = {}
    else:
        try:
            approval_payload = json.loads(approval.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            approval_payload = {}
            errors.append("RK3568 验收阈值批准不是合法 JSON")

    if any(
        approval_payload.get(field) != value
        for field, value in {
            "schema_version": RK3568_SCHEMA_VERSION,
            "scope": expected_scope,
            "target_platform": "rk3568",
            "approved": True,
        }.items()
    ):
        errors.append("RK3568 验收阈值批准状态或范围错误")
    for field in ["signed_by", "role", "signed_at", "approval_id"]:
        if not approval_payload.get(field):
            errors.append(f"RK3568 验收阈值批准缺少字段: {field}")
    approved_toolkit_versions = approval_payload.get("approved_toolkit_versions")
    if (
        not isinstance(approved_toolkit_versions, list)
        or not approved_toolkit_versions
        or any(not isinstance(value, str) or not value for value in approved_toolkit_versions)
    ):
        errors.append("RK3568 批准缺少受控 Toolkit2 版本列表")
        approved_toolkit_versions = []

    thresholds = approval_payload.get("thresholds", {})
    threshold_rules = {
        "min_test_samples_per_task": lambda value: _finite(value) and value >= 1000,
        "max_raw_abs_error": lambda value: _finite(value) and 0 < value < 1,
        "max_calibrated_abs_error": lambda value: _finite(value) and 0 < value < 1,
        "max_p95_latency_ms": lambda value: _finite(value) and value > 0,
        "max_peak_memory_mb": lambda value: _finite(value) and value > 0,
        "max_temperature_c": lambda value: _finite(value) and 0 < value <= 125,
        "min_soak_minutes": lambda value: _finite(value) and value >= 30,
        "max_inference_failures": lambda value: (
            isinstance(value, int) and not isinstance(value, bool) and value == 0
        ),
        "min_missingness_scenarios": lambda value: _finite(value) and value >= 1,
    }
    for field, rule in threshold_rules.items():
        if not rule(thresholds.get(field)):
            errors.append(f"RK3568 批准阈值非法: {field}")

    tasks = report.get("tasks")
    if not isinstance(tasks, dict) or set(tasks) != set(LABELS):
        errors.append("RK3568 验证四任务不完整")
        tasks = {}
    onnx_models = onnx_manifest.get("models", {})
    for task in LABELS:
        item = tasks.get(task)
        source = onnx_models.get(task)
        if not isinstance(item, dict) or not isinstance(source, dict):
            continue
        if item.get("task") != task or item.get("selected_model_id") != selected_models.get(task):
            errors.append(f"{task}: RK3568 模型绑定错误")
        for field in ["onnx_file", "onnx_sha256"]:
            if item.get(field) != source.get(field):
                errors.append(f"{task}: RK3568 {field} 与产品 ONNX 不一致")
        if (
            _file(
                root,
                item.get("rknn_file"),
                item.get("rknn_sha256"),
                root / "deploy" / "product_candidates" / "rknn",
            )
            is None
        ):
            errors.append(f"{task}: 正式 RKNN 文件缺失、越界或 hash 不匹配")
        conversion_path = _file(
            root,
            item.get("conversion_manifest"),
            item.get("conversion_manifest_sha256"),
            root / "deploy" / "product_candidates" / "rknn",
        )
        conversion: dict[str, Any] = {}
        if conversion_path is None:
            errors.append(f"{task}: RKNN 转换 manifest 缺失、越界或 hash 不匹配")
        else:
            try:
                conversion = json.loads(conversion_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                errors.append(f"{task}: RKNN 转换 manifest 不是合法 JSON")
            expected_conversion = {
                "schema_version": "1.0.0",
                "status": "CONVERTED_NOT_DEVICE_VALIDATED",
                "scope": "商业授权中国目标人群正式模型 / RKNN转换候选 / 未实机验收",
                "target_platform": "rk3568",
                "product_conversion": True,
                "candidate_only": True,
                "product_model_complete": False,
                "toolkit": "RKNN Toolkit2",
                "onnx_file": source.get("onnx_file"),
                "onnx_sha256": source.get("onnx_sha256"),
                "rknn_file": item.get("rknn_file"),
                "rknn_sha256": item.get("rknn_sha256"),
                "contains_raw_health_values": False,
            }
            if any(conversion.get(field) != value for field, value in expected_conversion.items()):
                errors.append(f"{task}: RKNN 转换 manifest 与当前候选不一致")
            dataset_list = (root / str(conversion.get("dataset_list_file", ""))).resolve()
            calibration_root = (root / "artifacts" / "rknn_calibration" / "product").resolve()
            if (
                calibration_root not in dataset_list.parents
                or not dataset_list.is_file()
                or _sha256(dataset_list) != conversion.get("dataset_list_sha256")
                or any(
                    marker in dataset_list.as_posix().casefold()
                    for marker in ["synthetic", "nhanes", "engineering"]
                )
            ):
                errors.append(f"{task}: RKNN 转换校准列表缺失、越界或 hash 错误")
            if (
                not conversion.get("toolkit_version")
                or conversion.get("toolkit_version") not in approved_toolkit_versions
                or conversion.get("quantization")
                != {"enabled": True, "dtype": "asymmetric_quantized-8"}
            ):
                errors.append(f"{task}: RKNN Toolkit2 版本或量化配置非法")
        evidence = _file(
            root,
            item.get("device_evidence"),
            item.get("device_evidence_sha256"),
            root / "reports" / "rk3568_device",
        )
        if evidence is None:
            errors.append(f"{task}: RK3568 实机证据缺失、越界或 hash 不匹配")
            continue
        try:
            measured = json.loads(evidence.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            errors.append(f"{task}: RK3568 实机证据不是合法 JSON")
            continue
        fixed = {
            "status": "PASS",
            "scope": expected_scope,
            "task": task,
            "target_platform": "rk3568",
            "hardware_measured": True,
            "simulated": False,
            "runtime_backend": "RKNNLite2",
            "selected_model_id": selected_models.get(task),
            "onnx_file": source.get("onnx_file"),
            "onnx_sha256": source.get("onnx_sha256"),
            "rknn_file": item.get("rknn_file"),
            "rknn_sha256": item.get("rknn_sha256"),
            "conversion_manifest": item.get("conversion_manifest"),
            "conversion_manifest_sha256": item.get("conversion_manifest_sha256"),
        }
        if any(measured.get(field) != value for field, value in fixed.items()):
            errors.append(f"{task}: RK3568 实机证据身份或模型绑定错误")
        if (
            not isinstance(measured.get("runtime_version"), str)
            or not measured.get("runtime_version")
            or not _sha256_value(measured.get("device_identity_sha256"))
            or "rk3568" not in str(measured.get("device_compatible", "")).casefold()
        ):
            errors.append(f"{task}: RK3568 运行时版本或设备身份 hash 缺失")
        if (
            measured.get("contains_raw_health_values") is not False
            or not _sha256_value(measured.get("input_sha256"))
            or not _sha256_value(measured.get("missingness_input_sha256"))
        ):
            errors.append(f"{task}: RK3568 实机证据的隐私边界或输入 hash 非法")
        if (
            measured.get("rknn_toolkit_version") != conversion.get("toolkit_version")
            or measured.get("quantization") != conversion.get("quantization")
            or measured.get("dataset_list_sha256") != conversion.get("dataset_list_sha256")
        ):
            errors.append(f"{task}: RK3568 实机证据未绑定当前转换环境")
        metrics = {
            "test_samples": (
                lambda value: (
                    _finite(value)
                    and value >= thresholds.get("min_test_samples_per_task", math.inf)
                )
            ),
            "raw_max_abs_error": (
                lambda value: (
                    _finite(value) and 0 <= value <= thresholds.get("max_raw_abs_error", -1)
                )
            ),
            "calibrated_max_abs_error": (
                lambda value: (
                    _finite(value) and 0 <= value <= thresholds.get("max_calibrated_abs_error", -1)
                )
            ),
            "p95_latency_ms": (
                lambda value: (
                    _finite(value) and 0 <= value <= thresholds.get("max_p95_latency_ms", -1)
                )
            ),
            "peak_memory_mb": (
                lambda value: (
                    _finite(value) and 0 <= value <= thresholds.get("max_peak_memory_mb", -1)
                )
            ),
            "max_temperature_c": (
                lambda value: (
                    _finite(value) and 0 <= value <= thresholds.get("max_temperature_c", -1)
                )
            ),
            "soak_minutes": (
                lambda value: (
                    _finite(value) and value >= thresholds.get("min_soak_minutes", math.inf)
                )
            ),
            "inference_failures": (
                lambda value: (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and value == thresholds.get("max_inference_failures")
                )
            ),
            "missingness_scenarios": (
                lambda value: (
                    _finite(value)
                    and value >= thresholds.get("min_missingness_scenarios", math.inf)
                )
            ),
        }
        for field, rule in metrics.items():
            if not rule(measured.get(field)):
                errors.append(f"{task}: RK3568 实机指标未达批准阈值: {field}")
            if item.get(field) != measured.get(field):
                errors.append(f"{task}: RK3568 汇总与实机证据不一致: {field}")

    return {
        "status": "PASS" if not errors else "BLOCKED",
        "hardware_validation_complete": not errors,
        "product_model_complete": False,
        "report": report_path.relative_to(root).as_posix(),
        "report_sha256": _sha256(report_path),
        "errors": errors,
    }
