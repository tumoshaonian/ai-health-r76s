"""Atomic promotion of a fully accepted product ONNX bundle."""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import onnx
from google.protobuf.message import DecodeError

from health_model import DISCLAIMER
from health_model.nhanes import LABELS
from health_model.product_onnx import PRODUCT_ONNX_SCOPE

PRODUCT_RELEASE_SCOPE = "商业授权中国目标人群正式上线模型 / 最终验收通过的不可变发布包"
FORBIDDEN_SOURCE_MARKERS = {
    "synthetic",
    "synthetic_demo",
    "nhanes",
    "engineering_baseline",
    "engineering_baselines",
    "engineering_nhanes",
}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _blocked(reason: str, errors: list[str]) -> dict[str, Any]:
    return {
        "status": "BLOCKED",
        "product_release_complete": False,
        "product_model_complete": False,
        "reason": reason,
        "errors": errors,
    }


def _inside(root: Path, relative: object) -> Path | None:
    if not isinstance(relative, str) or not relative:
        return None
    path = (root / relative).resolve()
    return path if root.resolve() in path.parents else None


def _read_json(path: Path, label: str, errors: list[str]) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"{label} 无法读取: {exc}")
        return {}
    if not isinstance(payload, dict):
        errors.append(f"{label} 必须为 JSON 对象")
        return {}
    return payload


def _validated_sources(
    root: Path,
    acceptance_validation: dict[str, Any],
    acceptance_report_path: Path,
) -> tuple[dict[str, Any], Path | None, dict[str, Any], list[str]]:
    errors: list[str] = []
    if (
        acceptance_validation.get("status") != "PASS"
        or acceptance_validation.get("product_training_allowed") is not True
        or acceptance_validation.get("product_model_complete") is not True
    ):
        return {}, None, {}, list(acceptance_validation.get("errors", ["产品最终验收尚未通过"]))
    expected_acceptance = (root / "reports" / "product_acceptance.json").resolve()
    if acceptance_report_path.resolve() != expected_acceptance or not expected_acceptance.is_file():
        return {}, None, {}, ["产品发布只能绑定标准最终验收报告路径"]
    if file_sha256(expected_acceptance) != acceptance_validation.get("acceptance_report_sha256"):
        return {}, None, {}, ["最终验收报告在验收后发生变化"]
    report = _read_json(expected_acceptance, "最终验收报告", errors)
    expected_report = {
        "status": "PASS",
        "product_model": True,
        "selected_models": acceptance_validation.get("selected_models"),
        "product_onnx_manifest": acceptance_validation.get("product_onnx_manifest"),
        "product_onnx_manifest_sha256": acceptance_validation.get("product_onnx_manifest_sha256"),
        "product_api_smoke_report": acceptance_validation.get("product_api_smoke_report"),
        "product_api_smoke_report_sha256": acceptance_validation.get(
            "product_api_smoke_report_sha256"
        ),
    }
    for field, value in expected_report.items():
        if report.get(field) != value:
            errors.append(f"最终验收报告 {field} 与已验证结果不一致")
    attestation = report.get("final_attestation", {})
    if (
        not isinstance(attestation, dict)
        or attestation.get("approved") is not True
        or attestation.get("no_fabricated_data_or_evidence") is not True
        or any(
            not attestation.get(field)
            for field in ["signed_by", "role", "signed_at", "approval_id"]
        )
    ):
        errors.append("最终验收责任签署不完整")

    manifest_path = _inside(root, report.get("product_onnx_manifest"))
    allowed = (root / "deploy" / "product_candidates" / "onnx").resolve()
    if (
        manifest_path is None
        or allowed not in manifest_path.parents
        or manifest_path.name != "model_manifest.json"
        or not manifest_path.is_file()
    ):
        errors.append("最终验收绑定的产品 ONNX manifest 不存在或越界")
        return report, None, {}, errors
    if file_sha256(manifest_path) != report.get("product_onnx_manifest_sha256"):
        errors.append("产品 ONNX manifest 在最终验收后发生变化")
    api_smoke_path = _inside(root, report.get("product_api_smoke_report"))
    allowed_api_smoke = (root / "artifacts" / "product_api_smoke").resolve()
    if (
        api_smoke_path is None
        or allowed_api_smoke not in api_smoke_path.parents
        or api_smoke_path.name != "api_smoke_report.json"
        or not api_smoke_path.is_file()
        or file_sha256(api_smoke_path) != report.get("product_api_smoke_report_sha256")
    ):
        errors.append("最终验收绑定的候选 API 烟雾报告缺失、越界或已变化")
    manifest = _read_json(manifest_path, "产品 ONNX manifest", errors)
    expected_manifest = {
        "status": "PASS",
        "scope": PRODUCT_ONNX_SCOPE,
        "candidate_only": True,
        "product_onnx_candidate_complete": True,
        "product_model_complete": False,
        "selected_models": report.get("selected_models"),
    }
    for field, value in expected_manifest.items():
        if manifest.get(field) != value:
            errors.append(f"产品 ONNX manifest {field} 不符合发布条件")
    normalized_paths = json.dumps(manifest, ensure_ascii=False).casefold()
    if any(marker in normalized_paths for marker in FORBIDDEN_SOURCE_MARKERS):
        errors.append("产品 ONNX manifest 引用了工程或 Demo 资产")
    return report, manifest_path, manifest, errors


def _source_model_errors(
    root: Path,
    manifest_path: Path,
    manifest: dict[str, Any],
) -> tuple[dict[str, tuple[dict[str, Any], Path]], list[str]]:
    errors: list[str] = []
    models = manifest.get("models")
    if not isinstance(models, dict) or set(models) != set(LABELS):
        return {}, ["产品 ONNX manifest 四任务不完整"]
    records: dict[str, tuple[dict[str, Any], Path]] = {}
    for task in LABELS:
        item = models.get(task)
        if not isinstance(item, dict):
            errors.append(f"{task}: 产品 ONNX 任务记录类型错误")
            continue
        source = _inside(root, item.get("onnx_file"))
        features = item.get("features")
        if (
            source is None
            or source.parent != manifest_path.parent.resolve()
            or not source.is_file()
            or file_sha256(source) != item.get("onnx_sha256")
        ):
            errors.append(f"{task}: 待发布 ONNX 文件不存在、越界或 SHA256 不匹配")
            continue
        if (
            item.get("task") != task
            or item.get("selected_model_id") != manifest.get("selected_models", {}).get(task)
            or not isinstance(features, list)
            or not features
            or any(not isinstance(feature, str) or not feature for feature in features)
            or len(features) != len(set(features))
        ):
            errors.append(f"{task}: 待发布 ONNX 任务、模型或特征绑定错误")
        threshold = item.get("threshold")
        if (
            isinstance(threshold, bool)
            or not isinstance(threshold, (int, float))
            or not math.isfinite(float(threshold))
            or not 0 <= float(threshold) <= 1
        ):
            errors.append(f"{task}: 待发布阈值非法")
        try:
            onnx.checker.check_model(onnx.load(source))
        except (OSError, DecodeError, ValueError, onnx.checker.ValidationError) as exc:
            errors.append(f"{task}: 待发布 ONNX checker 失败: {exc}")
        records[task] = (item, source)
    return records, errors


def _schemas(records: dict[str, tuple[dict[str, Any], Path]]) -> tuple[dict, dict]:
    input_schema = {
        "schema_version": "1.0.0",
        "scope": PRODUCT_RELEASE_SCOPE,
        "product_model": True,
        "contains_person_identifier": False,
        "missing_value": "null",
        "tensor_dtype": "float32",
        "tasks": {
            task: {
                "features": item["features"],
                "tensor_shape": ["batch", len(item["features"])],
            }
            for task, (item, _source) in records.items()
        },
        "units_reference": "docs/data/feature_dictionary.csv",
    }
    output_schema = {
        "schema_version": "1.0.0",
        "scope": PRODUCT_RELEASE_SCOPE,
        "product_model": True,
        "tasks": list(LABELS),
        "fields": {
            "probability": {"type": "number", "minimum": 0, "maximum": 1},
            "threshold": {"type": "number", "minimum": 0, "maximum": 1},
            "positive_screen": {"type": "boolean"},
        },
        "medical_disclaimer": DISCLAIMER,
    }
    return input_schema, output_schema


def promote_product_release(
    root: Path,
    acceptance_validation: dict[str, Any],
    acceptance_report_path: Path,
) -> dict[str, Any]:
    report, source_manifest_path, source_manifest, errors = _validated_sources(
        root, acceptance_validation, acceptance_report_path
    )
    if errors or source_manifest_path is None:
        return _blocked("最终验收或产品 ONNX 发布前复验失败", errors)
    records, model_errors = _source_model_errors(root, source_manifest_path, source_manifest)
    if model_errors:
        return _blocked("待发布四任务 ONNX 复验失败", model_errors)

    acceptance_sha = str(acceptance_validation["acceptance_report_sha256"])
    release_id = acceptance_sha[:16]
    final_root = root / "deploy" / "product_releases" / release_id
    final_manifest = final_root / "release_manifest.json"
    if final_root.exists():
        if not final_manifest.is_file():
            return _blocked("同一最终验收已有不完整发布目录，拒绝覆盖", [])
        return verify_product_release(root, final_manifest, acceptance_validation)

    timestamp = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%dT%H%M%S%f%z")
    staging = (
        root / "artifacts" / "product_release_staging" / (f"{release_id}-{os.getpid()}-{timestamp}")
    )
    staging.mkdir(parents=True, exist_ok=False)
    release_models: dict[str, dict[str, Any]] = {}
    for task, (item, source) in records.items():
        destination = staging / f"{task}.onnx"
        shutil.copy2(source, destination)
        copied_hash = file_sha256(destination)
        if copied_hash != item["onnx_sha256"]:
            return _blocked(f"{task}: ONNX 发布复制后 SHA256 变化", [])
        release_models[task] = {
            "task": task,
            "selected_model_id": item["selected_model_id"],
            "features": item["features"],
            "threshold": item["threshold"],
            "onnx_file": (final_root / destination.name).relative_to(root).as_posix(),
            "onnx_sha256": copied_hash,
            "source_onnx_file": source.relative_to(root).as_posix(),
            "source_onnx_sha256": item["onnx_sha256"],
            "byte_identical_to_accepted_candidate": True,
        }

    input_schema, output_schema = _schemas(records)
    for name, payload in [
        ("input_schema.json", input_schema),
        ("output_schema.json", output_schema),
    ]:
        (staging / name).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    attestation = report["final_attestation"]
    manifest = {
        "schema_version": "1.1.0",
        "status": "RELEASED",
        "scope": PRODUCT_RELEASE_SCOPE,
        "product_release_complete": True,
        "product_model": True,
        "release_id": release_id,
        "released_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
        "acceptance_report": acceptance_report_path.relative_to(root).as_posix(),
        "acceptance_report_sha256": acceptance_sha,
        "source_product_onnx_manifest": source_manifest_path.relative_to(root).as_posix(),
        "source_product_onnx_manifest_sha256": file_sha256(source_manifest_path),
        "source_product_api_smoke_report": acceptance_validation["product_api_smoke_report"],
        "source_product_api_smoke_report_sha256": acceptance_validation[
            "product_api_smoke_report_sha256"
        ],
        "selected_models": acceptance_validation["selected_models"],
        "models": release_models,
        "input_schema": (final_root / "input_schema.json").relative_to(root).as_posix(),
        "input_schema_sha256": file_sha256(staging / "input_schema.json"),
        "output_schema": (final_root / "output_schema.json").relative_to(root).as_posix(),
        "output_schema_sha256": file_sha256(staging / "output_schema.json"),
        "final_attestation": {
            "signed_by": attestation["signed_by"],
            "role": attestation["role"],
            "signed_at": attestation["signed_at"],
            "approval_id": attestation["approval_id"],
            "no_fabricated_data_or_evidence": True,
        },
        "medical_disclaimer": DISCLAIMER,
    }
    (staging / "release_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    final_root.parent.mkdir(parents=True, exist_ok=True)
    staging.replace(final_root)
    return verify_product_release(root, final_manifest, acceptance_validation)


def verify_product_release(
    root: Path,
    release_manifest_path: Path,
    acceptance_validation: dict[str, Any],
) -> dict[str, Any]:
    errors: list[str] = []
    manifest = _read_json(release_manifest_path, "产品发布 manifest", errors)
    acceptance_sha = acceptance_validation.get("acceptance_report_sha256")
    expected = {
        "schema_version": "1.1.0",
        "status": "RELEASED",
        "scope": PRODUCT_RELEASE_SCOPE,
        "product_release_complete": True,
        "product_model": True,
        "release_id": str(acceptance_sha)[:16],
        "acceptance_report": acceptance_validation.get("acceptance_report"),
        "acceptance_report_sha256": acceptance_sha,
        "source_product_onnx_manifest": acceptance_validation.get("product_onnx_manifest"),
        "source_product_onnx_manifest_sha256": acceptance_validation.get(
            "product_onnx_manifest_sha256"
        ),
        "source_product_api_smoke_report": acceptance_validation.get(
            "product_api_smoke_report"
        ),
        "source_product_api_smoke_report_sha256": acceptance_validation.get(
            "product_api_smoke_report_sha256"
        ),
        "selected_models": acceptance_validation.get("selected_models"),
        "medical_disclaimer": DISCLAIMER,
    }
    for field, value in expected.items():
        if manifest.get(field) != value:
            errors.append(f"产品发布 manifest {field} 绑定错误")
    run_root = release_manifest_path.parent.resolve()
    allowed = (root / "deploy" / "product_releases").resolve()
    if allowed not in run_root.parents or run_root.name != str(acceptance_sha)[:16]:
        errors.append("产品发布 manifest 路径非法")
    for path_field, hash_field, expected_name in [
        ("input_schema", "input_schema_sha256", "input_schema.json"),
        ("output_schema", "output_schema_sha256", "output_schema.json"),
    ]:
        path = _inside(root, manifest.get(path_field))
        if (
            path is None
            or path.parent != run_root
            or path.name != expected_name
            or not path.is_file()
            or file_sha256(path) != manifest.get(hash_field)
        ):
            errors.append(f"产品发布 {expected_name} 缺失、越界或 SHA256 不匹配")
    models = manifest.get("models")
    if not isinstance(models, dict) or set(models) != set(LABELS):
        errors.append("产品发布四任务不完整")
        models = {}
    for task in LABELS:
        item = models.get(task)
        if not isinstance(item, dict):
            continue
        path = _inside(root, item.get("onnx_file"))
        source = _inside(root, item.get("source_onnx_file"))
        if (
            path is None
            or path.parent != run_root
            or path.name != f"{task}.onnx"
            or not path.is_file()
            or file_sha256(path) != item.get("onnx_sha256")
            or item.get("byte_identical_to_accepted_candidate") is not True
            or item.get("onnx_sha256") != item.get("source_onnx_sha256")
            or source is None
            or not source.is_file()
            or file_sha256(source) != item.get("source_onnx_sha256")
        ):
            errors.append(f"{task}: 产品发布 ONNX 缺失、越界或不再等同已验收候选")
            continue
        try:
            onnx.checker.check_model(onnx.load(path))
        except (OSError, DecodeError, ValueError, onnx.checker.ValidationError) as exc:
            errors.append(f"{task}: 产品发布 ONNX checker 失败: {exc}")
    acceptance = _inside(root, manifest.get("acceptance_report"))
    source_manifest = _inside(root, manifest.get("source_product_onnx_manifest"))
    source_api_smoke = _inside(root, manifest.get("source_product_api_smoke_report"))
    if (
        acceptance is None
        or not acceptance.is_file()
        or file_sha256(acceptance) != manifest.get("acceptance_report_sha256")
    ):
        errors.append("产品发布绑定的最终验收报告已变化")
    if (
        source_manifest is None
        or not source_manifest.is_file()
        or file_sha256(source_manifest) != manifest.get("source_product_onnx_manifest_sha256")
    ):
        errors.append("产品发布绑定的源 ONNX manifest 已变化")
    if (
        source_api_smoke is None
        or not source_api_smoke.is_file()
        or file_sha256(source_api_smoke)
        != manifest.get("source_product_api_smoke_report_sha256")
    ):
        errors.append("产品发布绑定的候选 API 烟雾证据已变化")
    return {
        "status": "PASS" if not errors else "BLOCKED",
        "product_release_complete": not errors,
        "product_model_complete": not errors,
        "scope": PRODUCT_RELEASE_SCOPE,
        "release_manifest": release_manifest_path.relative_to(root).as_posix(),
        "release_manifest_sha256": file_sha256(release_manifest_path)
        if release_manifest_path.is_file()
        else None,
        "release_id": manifest.get("release_id"),
        "selected_models": manifest.get("selected_models", {}),
        "reason": "最终验收通过的产品发布包已原子提交并复验"
        if not errors
        else "产品发布包复验失败",
        "errors": errors,
    }
