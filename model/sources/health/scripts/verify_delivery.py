from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import joblib
import onnx
from google.protobuf.message import DecodeError

from health_model import BASELINE_SCOPE, DISCLAIMER
from health_model.api import HealthInput, predict_one
from health_model.modeling import ModelBundle
from health_model.nhanes import LABELS, validate_download_manifest
from health_model.product_api_smoke import verify_product_candidate_api_smoke
from health_model.product_onnx import (
    MAX_ALIGNMENT_ERROR,
    MIN_ALIGNMENT_SAMPLES,
    PRODUCT_ONNX_SCOPE,
)
from health_model.rk3568_validation import RK3568_REPORT, verify_rk3568_validation

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = ROOT / "expected" / "required_files.json"
RESULT_JSON = ROOT / "reports" / "delivery_verification.json"
RESULT_MD = ROOT / "reports" / "delivery_verification.md"
PRODUCT_ACCEPTANCE = ROOT / "reports" / "product_acceptance.json"
PRODUCT_ACCEPTANCE_CONTRACT = ROOT / "configs" / "product_acceptance_contract.json"


def check_engineering() -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    requirements = json.loads(REQUIRED.read_text(encoding="utf-8"))
    for relative in requirements["engineering_baseline"]:
        path = ROOT / relative
        if not path.is_file() or path.stat().st_size == 0:
            errors.append(f"缺少或为空: {relative}")

    environment = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_environment.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )
    if environment.returncode != 0:
        errors.append("隔离环境检查失败")

    try:
        validate_download_manifest(ROOT, ROOT / "reports" / "nhanes_download_manifest.json")
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        errors.append(f"NHANES 原始文件/hash 检查失败: {exc}")

    metrics_path = ROOT / "reports" / "engineering_baseline_metrics.json"
    if metrics_path.is_file():
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        if set(metrics) != set(LABELS):
            errors.append("工程指标任务集合不完整")
        for task in LABELS:
            if metrics.get(task, {}).get("scope") != BASELINE_SCOPE:
                errors.append(f"{task} 工程指标缺少正确 scope")

    for task in LABELS:
        checkpoint = ROOT / "checkpoints" / "engineering_baselines" / f"{task}.joblib"
        if not checkpoint.is_file():
            errors.append(f"缺少工程 checkpoint: {task}")
            continue
        bundle = joblib.load(checkpoint)
        if not isinstance(bundle, ModelBundle) or bundle.task != task:
            errors.append(f"工程 checkpoint 类型/任务不匹配: {task}")

        onnx_path = ROOT / "deploy" / "onnx" / f"{task}_logistic_reference.onnx"
        if not onnx_path.is_file():
            errors.append(f"缺少 ONNX: {task}")
        else:
            try:
                onnx.checker.check_model(onnx.load(onnx_path))
            except (OSError, onnx.checker.ValidationError) as exc:
                errors.append(f"ONNX checker 失败 {task}: {exc}")

    manifest_path = ROOT / "deploy" / "model_manifest.json"
    if not manifest_path.is_file():
        errors.append("缺少 Logistic ONNX model manifest")
    else:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest_models = manifest.get("models", [])
        if manifest.get("scope") != BASELINE_SCOPE or manifest.get("product_model") is not False:
            errors.append("Logistic ONNX manifest scope/product_model 错误")
        if {item.get("task") for item in manifest_models} != set(LABELS):
            errors.append("Logistic ONNX manifest 任务集合不完整")
        for item in manifest_models:
            if item.get("numeric_alignment") != "PASS":
                errors.append(f"ONNX 数值对齐失败: {item.get('task')}")
            if item.get("production_1000_real_test_gate") != "PASS":
                errors.append(
                    f"Logistic ONNX 真实 Test 样本不足 1000: "
                    f"{item.get('task')}={item.get('test_samples')}"
                )

    torch_metrics_path = ROOT / "reports" / "pytorch_onnx_metrics.json"
    if not torch_metrics_path.is_file():
        errors.append("缺少 PyTorch → ONNX 工程链路指标")
    else:
        torch_metrics = json.loads(torch_metrics_path.read_text(encoding="utf-8"))
        if set(torch_metrics) != set(LABELS):
            errors.append("PyTorch → ONNX 工程指标任务集合不完整")
        for task in LABELS:
            item = torch_metrics.get(task, {})
            if item.get("scope") != BASELINE_SCOPE:
                errors.append(f"PyTorch → ONNX scope 错误: {task}")
            if item.get("onnx_checker") != "PASS":
                errors.append(f"PyTorch ONNX checker 失败: {task}")
            if item.get("numeric_alignment") != "PASS":
                errors.append(f"PyTorch ONNX 数值对齐失败: {task}")
            if item.get("production_1000_real_test_gate") != "PASS":
                errors.append(
                    f"PyTorch ONNX 真实 Test 样本不足 1000: {task}={item.get('test_samples')}"
                )
            torch_onnx_path = ROOT / "deploy" / "onnx" / f"{task}_torch_mlp.onnx"
            if not torch_onnx_path.is_file():
                errors.append(f"缺少 PyTorch ONNX: {task}")
            else:
                try:
                    onnx.checker.check_model(onnx.load(torch_onnx_path))
                except (OSError, onnx.checker.ValidationError) as exc:
                    errors.append(f"PyTorch ONNX checker 失败 {task}: {exc}")

    try:
        sample = predict_one(HealthInput(age=50, gender=1))
        if sample.get("scope") != BASELINE_SCOPE or sample.get("disclaimer") != DISCLAIMER:
            errors.append("API scope/免责声明检查失败")
    except (OSError, TypeError, ValueError, KeyError) as exc:
        errors.append(f"API 推理检查失败: {exc}")

    cli = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "predict_cli.py")],
        cwd=ROOT,
        input='{"age": 50, "gender": 1}',
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )
    try:
        cli_payload = json.loads(cli.stdout)
    except json.JSONDecodeError:
        cli_payload = {}
    if (
        cli.returncode != 0
        or cli_payload.get("scope") != BASELINE_SCOPE
        or cli_payload.get("disclaimer") != DISCLAIMER
    ):
        errors.append("本机 CLI 推理/scope/免责声明检查失败")

    for task in LABELS:
        metadata_path = (
            ROOT / "artifacts" / "rknn_calibration" / "engineering_nhanes" / task / "metadata.json"
        )
        if not metadata_path.is_file():
            errors.append(f"缺少 RKNN 工程校准 metadata: {task}")
            continue
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        dataset_file = ROOT / str(metadata.get("dataset_file", ""))
        if (
            metadata.get("scope") != BASELINE_SCOPE
            or metadata.get("product_model") is not False
            or metadata.get("task") != task
            or metadata.get("samples", 0) < 256
            or metadata.get("contains_person_id") is not False
            or not dataset_file.is_file()
            or _sha256(dataset_file) != metadata.get("dataset_file_sha256")
        ):
            errors.append(f"RKNN 工程校准 metadata/hash 错误: {task}")

    forbidden_roots = [
        ROOT / "data",
        ROOT / "checkpoints",
        ROOT / "artifacts",
    ]
    forbidden_paths = [
        path.relative_to(ROOT).as_posix()
        for base in forbidden_roots
        for path in base.rglob("*")
        if "charls" in path.name.casefold()
    ]
    if forbidden_paths:
        errors.append(f"发现永久排除数据源资产路径: {forbidden_paths}")

    return errors, warnings


def check_first_loop() -> list[str]:
    errors = []
    expected_refs = [
        ROOT / "docs" / "reference" / "ai算法开发方案_V4(1).docx",
        ROOT / "docs" / "reference" / "模型训练报告(1).docx",
    ]
    missing = [path.relative_to(ROOT).as_posix() for path in expected_refs if not path.is_file()]
    if missing:
        errors.append(f"两份参考文档未到位，内容审计未完成: {missing}")
    return errors


def check_product_gate() -> dict:
    process = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "verify_product_data_gate.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )
    try:
        payload = json.loads(process.stdout)
    except json.JSONDecodeError:
        payload = {
            "status": "BLOCKED",
            "product_training_allowed": False,
            "errors": ["产品数据门禁未返回合法 JSON"],
        }
    valid_pass = (
        process.returncode == 0
        and payload.get("status") == "PASS"
        and payload.get("product_training_allowed") is True
    )
    valid_block = (
        process.returncode != 0
        and payload.get("status") == "BLOCKED"
        and payload.get("product_training_allowed") is False
    )
    if not valid_pass and not valid_block:
        payload["errors"] = payload.get("errors", []) + ["产品门禁退出状态不一致"]
        payload["status"] = "BLOCKED"
        payload["product_training_allowed"] = False
    return payload


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_bound_file(
    root: Path,
    relative: object,
    expected_hash: object,
    label: str,
    errors: list[str],
) -> Path | None:
    if not isinstance(relative, str) or not relative:
        errors.append(f"{label} 路径缺失")
        return None
    path = (root / relative).resolve()
    if root.resolve() not in path.parents or "templates" in path.parts or not path.is_file():
        errors.append(f"{label} 不存在、越界或为模板: {relative}")
        return None
    if not isinstance(expected_hash, str) or _sha256(path) != expected_hash:
        errors.append(f"{label} SHA256 不匹配: {relative}")
    return path


def _finite_number(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def _verify_product_onnx_binding(
    root: Path,
    report: dict,
    selected_models: dict,
    errors: list[str],
) -> tuple[Path | None, dict]:
    manifest_path = _verify_bound_file(
        root,
        report.get("product_onnx_manifest"),
        report.get("product_onnx_manifest_sha256"),
        "产品 ONNX manifest",
        errors,
    )
    if manifest_path is None:
        return None, {}
    allowed_manifest_root = (root / "deploy" / "product_candidates" / "onnx").resolve()
    if (
        allowed_manifest_root not in manifest_path.parents
        or manifest_path.name != "model_manifest.json"
    ):
        errors.append("产品 ONNX manifest 不在正式部署候选目录")
        return None, {}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"产品 ONNX manifest 无法读取: {exc}")
        return None, {}
    expected = {
        "status": "PASS",
        "scope": PRODUCT_ONNX_SCOPE,
        "candidate_only": True,
        "product_onnx_candidate_complete": True,
        "product_model_complete": False,
        "selected_models": selected_models,
    }
    for field, value in expected.items():
        if manifest.get(field) != value:
            errors.append(f"产品 ONNX manifest {field} 绑定错误")

    upstream_specs = [
        ("selection_report", "selection_report_sha256", "正式选模报告"),
        ("selection_approval", "selection_approval_sha256", "正式选模批准"),
        ("candidate_manifest", "candidate_manifest_sha256", "正式简单基线候选 manifest"),
    ]
    for path_field, hash_field, label in upstream_specs:
        bound = _verify_bound_file(
            root,
            manifest.get(path_field),
            manifest.get(hash_field),
            label,
            errors,
        )
        if path_field == "candidate_manifest" and bound is not None:
            allowed_candidate_root = (
                root / "checkpoints" / "product_candidates" / "simple_baseline"
            ).resolve()
            if allowed_candidate_root not in bound.parents or bound.name != "run_manifest.json":
                errors.append("产品 ONNX 未绑定正式简单基线候选 manifest")
        if (
            path_field == "selection_report"
            and bound is not None
            and bound != (root / "reports" / "formal_model_selection_report.json").resolve()
        ):
            errors.append("产品 ONNX 未绑定标准正式选模报告路径")
        if (
            path_field == "selection_approval"
            and bound is not None
            and bound != (root / "docs" / "compliance" / "model_selection_approval.json").resolve()
        ):
            errors.append("产品 ONNX 未绑定标准正式选模批准路径")

    models = manifest.get("models")
    if not isinstance(models, dict) or set(models) != set(LABELS):
        errors.append("产品 ONNX manifest 四任务不完整")
        return manifest_path, manifest
    run_root = manifest_path.parent.resolve()
    allowed_checkpoint_root = (root / "checkpoints" / "product_candidates").resolve()
    for task in LABELS:
        item = models.get(task)
        if not isinstance(item, dict):
            errors.append(f"{task}: 产品 ONNX 任务记录类型错误")
            continue
        features = item.get("features")
        if (
            not isinstance(features, list)
            or not features
            or any(not isinstance(feature, str) or not feature for feature in features)
            or len(features) != len(set(features))
        ):
            errors.append(f"{task}: 产品 ONNX 特征列表非法")
            features = []
        if item.get("selected_model_id") != selected_models.get(task):
            errors.append(f"{task}: 产品 ONNX 所选模型 ID 不匹配")
        if item.get("task") != task:
            errors.append(f"{task}: 产品 ONNX 任务字段不匹配")

        onnx_relative = item.get("onnx_file")
        onnx_path = (root / str(onnx_relative or "")).resolve()
        if (
            not isinstance(onnx_relative, str)
            or onnx_path.parent != run_root
            or not onnx_path.is_file()
        ):
            errors.append(f"{task}: 产品 ONNX 文件不存在或越界")
        else:
            if _sha256(onnx_path) != item.get("onnx_sha256"):
                errors.append(f"{task}: 产品 ONNX SHA256 不匹配")
            try:
                model = onnx.load(onnx_path)
                onnx.checker.check_model(model)
                metadata = {prop.key: prop.value for prop in model.metadata_props}
                inputs = model.graph.input
                input_dims = inputs[0].type.tensor_type.shape.dim if len(inputs) == 1 else []
                if len(input_dims) != 2 or input_dims[1].dim_value != len(features):
                    errors.append(f"{task}: 产品 ONNX 输入特征维度不匹配")
            except (OSError, DecodeError, ValueError, onnx.checker.ValidationError) as exc:
                errors.append(f"{task}: 产品 ONNX checker 失败: {exc}")
                metadata = {}
            expected_metadata = {
                "scope": PRODUCT_ONNX_SCOPE,
                "candidate_only": "true",
                "product_model_complete": "false",
                "task": task,
                "selected_model_id": str(selected_models.get(task, "")),
                "features_json": json.dumps(features, ensure_ascii=False),
                "platt_coefficient": str(item.get("platt_coefficient")),
                "platt_intercept": str(item.get("platt_intercept")),
                "threshold": str(item.get("threshold")),
                "selection_report_sha256": str(manifest.get("selection_report_sha256")),
                "selection_approval_sha256": str(manifest.get("selection_approval_sha256")),
                "candidate_manifest_sha256": str(manifest.get("candidate_manifest_sha256")),
            }
            for field, value in expected_metadata.items():
                if metadata.get(field) != value:
                    errors.append(f"{task}: 产品 ONNX metadata {field} 不匹配")

        checkpoint_relative = item.get("checkpoint")
        checkpoint = (root / str(checkpoint_relative or "")).resolve()
        if (
            not isinstance(checkpoint_relative, str)
            or allowed_checkpoint_root not in checkpoint.parents
            or not checkpoint.is_file()
            or _sha256(checkpoint) != item.get("checkpoint_sha256")
        ):
            errors.append(f"{task}: 产品 ONNX 未绑定当前正式 checkpoint")

        alignment_samples = item.get("alignment_samples")
        raw_error = item.get("raw_max_abs_error")
        calibrated_error = item.get("calibrated_max_abs_error")
        coefficient = item.get("platt_coefficient")
        intercept = item.get("platt_intercept")
        threshold = item.get("threshold")
        if (
            not isinstance(alignment_samples, int)
            or isinstance(alignment_samples, bool)
            or alignment_samples < MIN_ALIGNMENT_SAMPLES
            or item.get("checker") != "PASS"
            or item.get("numeric_alignment") != "PASS"
            or not _finite_number(raw_error)
            or not _finite_number(calibrated_error)
            or max(float(raw_error), float(calibrated_error)) > MAX_ALIGNMENT_ERROR
            or not _finite_number(coefficient)
            or not _finite_number(intercept)
            or not _finite_number(threshold)
            or not 0 <= float(threshold) <= 1
        ):
            errors.append(f"{task}: 产品 ONNX 样本/对齐/校准验收失败")
    return manifest_path, manifest


def _verify_product_api_smoke_binding(
    root: Path,
    report: dict,
    post_validation: dict,
    selected_models: dict,
    onnx_manifest_path: Path | None,
    onnx_manifest: dict,
    errors: list[str],
) -> None:
    for field in ["product_api_smoke_report", "product_api_smoke_report_sha256"]:
        if report.get(field) != post_validation.get(field):
            errors.append(f"产品验收报告与上线前验证的候选 API 证据不一致: {field}")
    smoke_path = _verify_bound_file(
        root,
        report.get("product_api_smoke_report"),
        report.get("product_api_smoke_report_sha256"),
        "产品候选 API 烟雾报告",
        errors,
    )
    allowed_smoke_root = (root / "artifacts" / "product_api_smoke").resolve()
    if (
        smoke_path is None
        or allowed_smoke_root not in smoke_path.parents
        or smoke_path.name != "api_smoke_report.json"
    ):
        errors.append("产品候选 API 烟雾报告不在标准原子证据目录")
        return
    if onnx_manifest_path is None or not onnx_manifest:
        errors.append("缺少可用于候选 API 实时复验的产品 ONNX manifest")
        return
    models = onnx_manifest.get("models")
    if not isinstance(models, dict) or set(models) != set(LABELS):
        errors.append("产品 ONNX manifest 无法重建候选 API 复验绑定")
        return
    selected_checkpoints = {
        task: {
            "model_id": selected_models.get(task),
            "path": item.get("checkpoint"),
            "sha256": item.get("checkpoint_sha256"),
        }
        for task, item in models.items()
        if isinstance(item, dict)
    }
    selection_validation = {
        "status": "PASS",
        "formal_model_selection_complete": True,
        "product_model_complete": False,
        "selection_report": onnx_manifest.get("selection_report"),
        "selection_report_sha256": onnx_manifest.get("selection_report_sha256"),
        "selection_approval": onnx_manifest.get("selection_approval"),
        "selection_approval_sha256": onnx_manifest.get("selection_approval_sha256"),
        "candidate_manifest": onnx_manifest.get("candidate_manifest"),
        "candidate_manifest_sha256": onnx_manifest.get("candidate_manifest_sha256"),
        "selected_models": selected_models,
        "selected_checkpoints": selected_checkpoints,
        "errors": [],
    }
    product_onnx_validation = {
        "status": "PASS",
        "product_onnx_candidate_complete": True,
        "product_model_complete": False,
        "manifest": onnx_manifest_path.relative_to(root).as_posix(),
        "manifest_sha256": _sha256(onnx_manifest_path),
        "selected_models": selected_models,
        "models": models,
        "errors": [],
    }
    verified = verify_product_candidate_api_smoke(
        root,
        smoke_path,
        selection_validation,
        product_onnx_validation,
    )
    if (
        verified.get("status") != "PASS"
        or verified.get("product_api_smoke_complete") is not True
        or verified.get("report_sha256") != report.get("product_api_smoke_report_sha256")
        or verified.get("selected_models") != selected_models
    ):
        errors.extend(["产品候选 API 烟雾未通过最终验收实时复验", *verified.get("errors", [])])


def check_product_acceptance(
    product_gate: dict,
    root: Path = ROOT,
    report_path: Path = PRODUCT_ACCEPTANCE,
    contract_path: Path = PRODUCT_ACCEPTANCE_CONTRACT,
) -> dict:
    if product_gate.get("status") != "PASS" or not product_gate.get("product_training_allowed"):
        return {
            "status": "BLOCKED",
            "errors": product_gate.get("errors", ["正式产品数据门禁未通过"]),
            "product_training_allowed": False,
        }

    errors: list[str] = []
    try:
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "status": "BLOCKED",
            "errors": [f"产品验收合同无法读取: {exc}"],
            "product_training_allowed": True,
        }
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "status": "BLOCKED",
            "errors": [f"产品验收报告无法读取: {exc}"],
            "product_training_allowed": True,
        }

    if report.get("schema_version") != contract.get("schema_version"):
        errors.append("产品验收报告 schema_version 不匹配")
    if report.get("scope") != contract.get("scope"):
        errors.append("产品验收 scope 不匹配")
    if report.get("status") != "PASS" or report.get("product_model") is not True:
        errors.append("产品验收报告未明确 PASS/product_model=true")
    if set(report.get("tasks", [])) != set(contract["required_tasks"]):
        errors.append("产品验收任务集合不完整")
    for check in contract["required_checks"]:
        if report.get("checks", {}).get(check) is not True:
            errors.append(f"产品最终检查未通过: {check}")

    for field in contract.get("required_upstream_binding_fields", []):
        if not report.get(field):
            errors.append(f"产品验收报告缺少上线前验证绑定字段: {field}")
    expected_post_path = contract.get("post_selection_validation_path")
    if report.get("post_selection_validation") != expected_post_path:
        errors.append("产品验收未绑定标准上线前验证结果路径")
    post_path = _verify_bound_file(
        root,
        report.get("post_selection_validation"),
        report.get("post_selection_validation_sha256"),
        "上线前验证结果",
        errors,
    )
    post_validation: dict = {}
    if post_path is not None:
        try:
            post_validation = json.loads(post_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"上线前验证结果不是合法 JSON: {exc}")
    if (
        post_validation.get("status") != "PASS"
        or post_validation.get("post_selection_validation_complete") is not True
        or post_validation.get("product_model_complete") is not False
    ):
        errors.append("上线前验证结果未明确 PASS/complete 且 product_model_complete=false")
    upstream_pairs = [
        (
            "post_selection_evidence_report",
            "post_selection_evidence_report_sha256",
            "validation_report",
            "validation_report_sha256",
            "上线前证据报告",
        ),
        (
            "post_selection_approval",
            "post_selection_approval_sha256",
            "validation_approval",
            "validation_approval_sha256",
            "上线前验证批准",
        ),
    ]
    for (
        report_path_field,
        report_hash_field,
        post_path_field,
        post_hash_field,
        label,
    ) in upstream_pairs:
        if report.get(report_path_field) != post_validation.get(post_path_field) or report.get(
            report_hash_field
        ) != post_validation.get(post_hash_field):
            errors.append(f"产品验收报告与已通过上线前验证不一致: {label}")
        _verify_bound_file(
            root,
            report.get(report_path_field),
            report.get(report_hash_field),
            label,
            errors,
        )
    selected_models = post_validation.get("selected_models")
    if (
        not isinstance(selected_models, dict)
        or set(selected_models) != set(contract["required_tasks"])
        or report.get("selected_models") != selected_models
    ):
        errors.append("产品验收所选模型与已通过上线前验证不一致")
        selected_models = {}
    onnx_manifest_path, onnx_manifest = _verify_product_onnx_binding(
        root, report, selected_models, errors
    )
    _verify_product_api_smoke_binding(
        root,
        report,
        post_validation,
        selected_models,
        onnx_manifest_path,
        onnx_manifest,
        errors,
    )
    rk3568_path = _verify_bound_file(
        root,
        report.get("rk3568_validation_report"),
        report.get("rk3568_validation_report_sha256"),
        "RK3568 实机验证报告",
        errors,
    )
    rk3568_result: dict = {"status": "BLOCKED", "errors": []}
    if rk3568_path is not None:
        if report.get("rk3568_validation_report") != RK3568_REPORT:
            errors.append("产品验收未绑定标准 RK3568 实机验证报告路径")
        elif onnx_manifest_path is None:
            errors.append("RK3568 实机验证无法绑定缺失的产品 ONNX manifest")
        else:
            rk3568_result = verify_rk3568_validation(
                root,
                rk3568_path,
                expected_scope=contract["scope"],
                onnx_manifest_path=onnx_manifest_path,
                onnx_manifest=onnx_manifest,
                selected_models=selected_models,
            )
            if rk3568_result.get("status") != "PASS":
                errors.extend(["RK3568 实机验证未通过最终验收实时复验", *rk3568_result["errors"]])

    artifact_roles: set[str] = set()
    artifact_paths: set[str] = set()
    artifacts = report.get("artifacts", [])
    if not isinstance(artifacts, list):
        errors.append("产品验收 artifacts 必须为列表")
        artifacts = []
    for item in artifacts:
        if not isinstance(item, dict):
            errors.append("产品验收证据条目必须为对象")
            continue
        role = item.get("role")
        relative = str(item.get("path", ""))
        missing_fields = [
            field
            for field in contract.get("artifact_item_required_fields", [])
            if field not in item
        ]
        if missing_fields:
            errors.append(f"产品验收证据字段缺失 {relative}: {missing_fields}")
        if item.get("scope") != contract.get("scope"):
            errors.append(f"产品验收证据 scope 不匹配: {relative}")
        if item.get("product_evidence") is not True:
            errors.append(f"产品验收证据未明确 product_evidence=true: {relative}")
        if contract.get("unique_artifact_roles_required") and role in artifact_roles:
            errors.append(f"产品验收证据角色重复: {role}")
        artifact_roles.add(role)
        normalized_relative = relative.replace("\\", "/").casefold()
        if contract.get("unique_artifact_paths_required") and normalized_relative in artifact_paths:
            errors.append(f"多个产品验收角色复用了同一证据路径: {relative}")
        artifact_paths.add(normalized_relative)
        forbidden_markers = contract.get("forbidden_artifact_path_markers", [])
        if any(str(marker).casefold() in normalized_relative for marker in forbidden_markers):
            errors.append(f"产品验收证据来自被排除的工程/demo 数据范围: {relative}")
        path = (root / relative).resolve()
        if (
            not relative
            or root.resolve() not in path.parents
            or "templates" in path.parts
            or not path.is_file()
        ):
            errors.append(f"产品验收证据不存在、越界或为模板: {relative}")
            continue
        if _sha256(path) != item.get("sha256"):
            errors.append(f"产品验收证据 hash 不匹配: {relative}")
    missing_roles = sorted(set(contract["required_artifact_roles"]) - artifact_roles)
    if missing_roles:
        errors.append(f"产品验收证据角色缺失: {missing_roles}")
    rk3568_artifact = next(
        (
            item
            for item in artifacts
            if isinstance(item, dict) and item.get("role") == "rk3568_hardware_validation_report"
        ),
        {},
    )
    if rk3568_artifact.get("path") != report.get("rk3568_validation_report") or rk3568_artifact.get(
        "sha256"
    ) != report.get("rk3568_validation_report_sha256"):
        errors.append("RK3568 实机验证 artifact 未绑定标准实机报告")

    attestation = report.get("final_attestation", {})
    if attestation.get("approved") is not True:
        errors.append("产品最终责任人未批准")
    if attestation.get("no_fabricated_data_or_evidence") is not True:
        errors.append("未明确签署无伪造数据/授权/指标声明")
    for field in ["signed_by", "role", "signed_at", "approval_id"]:
        if not attestation.get(field):
            errors.append(f"产品最终签署缺少字段: {field}")

    return {
        "status": "PASS" if not errors else "BLOCKED",
        "errors": errors,
        "product_training_allowed": True,
        "product_model_complete": not errors,
        "acceptance_report": report_path.relative_to(root).as_posix(),
        "acceptance_report_sha256": _sha256(report_path),
        "product_onnx_manifest": report.get("product_onnx_manifest"),
        "product_onnx_manifest_sha256": report.get("product_onnx_manifest_sha256"),
        "product_api_smoke_report": report.get("product_api_smoke_report"),
        "product_api_smoke_report_sha256": report.get("product_api_smoke_report_sha256"),
        "rk3568_validation_report": report.get("rk3568_validation_report"),
        "rk3568_validation_report_sha256": report.get("rk3568_validation_report_sha256"),
        "selected_models": report.get("selected_models", {}),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--engineering-only",
        action="store_true",
        help="只以工程核心 PASS 决定退出码；仍报告首轮和产品阻塞。",
    )
    parser.add_argument("--quiet", action="store_true", help="不向标准输出打印完整 JSON。")
    args = parser.parse_args()

    engineering_errors, engineering_warnings = check_engineering()
    first_loop_errors = check_first_loop()
    product = check_product_gate()
    product_acceptance = check_product_acceptance(product)
    result = {
        "scope": (
            "商业授权中国目标人群正式上线模型"
            if product_acceptance["status"] == "PASS"
            else BASELINE_SCOPE
        ),
        "engineering_core": {
            "status": "PASS" if not engineering_errors else "FAIL",
            "errors": engineering_errors,
            "warnings": engineering_warnings,
        },
        "first_loop": {
            "status": "PASS" if not engineering_errors and not first_loop_errors else "BLOCKED",
            "errors": engineering_errors + first_loop_errors,
        },
        "product_final_acceptance": product_acceptance,
        "claim": (
            "正式产品模型已通过全部验收。"
            if product_acceptance["status"] == "PASS"
            else (
                "工程核心基线已完成；参考文档审计和正式上线模型仍被真实输入/授权阻塞。"
                if not engineering_errors
                else "工程核心基线尚未通过自动验证。"
            )
        ),
    }
    RESULT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# 自动交付验证",
        "",
        f"- 工程核心：{result['engineering_core']['status']}",
        f"- 首次 Loop：{result['first_loop']['status']}",
        f"- 产品最终验收：{product_acceptance['status']}",
        f"- 准确声明：{result['claim']}",
        "",
        "## 工程警告",
        "",
    ]
    lines.extend(f"- {item}" for item in engineering_warnings)
    lines.extend(["", "## 首次 Loop 阻塞", ""])
    lines.extend(f"- {item}" for item in first_loop_errors)
    lines.extend(["", "## 产品最终阻塞（节选）", ""])
    lines.extend(f"- {item}" for item in product_acceptance.get("errors", [])[:20])
    lines.extend(["", DISCLAIMER])
    RESULT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if not args.quiet:
        print(json.dumps(result, ensure_ascii=False, indent=2))

    if args.engineering_only:
        return 0 if not engineering_errors else 1
    return 0 if result["product_final_acceptance"]["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
