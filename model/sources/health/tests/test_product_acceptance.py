from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import onnx
import pytest
from onnx import TensorProto, helper

from health_model.api import HealthInput
from health_model.product_api_smoke import (
    run_product_candidate_api_smoke,
    verify_product_candidate_api_smoke,
)
from health_model.product_onnx import PRODUCT_ONNX_SCOPE
from health_model.product_release import promote_product_release, verify_product_release
from health_model.product_release_runtime import (
    ProductReleaseRuntime,
    run_product_release_api_smoke,
)
from scripts.verify_delivery import check_product_acceptance

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONTRACT = PROJECT_ROOT / "configs" / "product_acceptance_contract.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _product_onnx_manifest(root: Path, selected_models: dict[str, str]) -> Path:
    candidate_manifest = (
        root
        / "checkpoints"
        / "product_candidates"
        / "simple_baseline"
        / "software-test"
        / "run_manifest.json"
    )
    selection_report = root / "reports" / "formal_model_selection_report.json"
    selection_approval = root / "docs" / "compliance" / "model_selection_approval.json"
    for path, payload in [
        (candidate_manifest, {"software_test_only": "candidate"}),
        (selection_report, {"software_test_only": "selection-report"}),
        (selection_approval, {"software_test_only": "selection-approval"}),
    ]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")

    run_root = root / "deploy" / "product_candidates" / "onnx" / "software-test"
    run_root.mkdir(parents=True, exist_ok=True)
    features = ["age", "gender"]
    records = {}
    for task, model_id in selected_models.items():
        checkpoint = (
            root
            / "checkpoints"
            / "product_candidates"
            / "formal_selection"
            / "software-test"
            / f"{task}.joblib"
        )
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        checkpoint.write_bytes(f"SOFTWARE TEST CHECKPOINT {task}".encode())
        onnx_path = run_root / f"{task}.onnx"
        graph = helper.make_graph(
            [
                helper.make_node(
                    "Constant",
                    [],
                    ["zero"],
                    value=helper.make_tensor("zero_value", TensorProto.FLOAT, [], [0.0]),
                ),
                helper.make_node("IsNaN", ["features"], ["nan_mask"]),
                helper.make_node("Where", ["nan_mask", "zero", "features"], ["imputed"]),
                helper.make_node("Sigmoid", ["imputed"], ["raw_probability"]),
            ],
            f"software-test-{task}",
            [helper.make_tensor_value_info("features", TensorProto.FLOAT, [None, 2])],
            [helper.make_tensor_value_info("raw_probability", TensorProto.FLOAT, [None, 2])],
        )
        model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 18)])
        metadata = {
            "scope": PRODUCT_ONNX_SCOPE,
            "candidate_only": "true",
            "product_model_complete": "false",
            "task": task,
            "selected_model_id": model_id,
            "features_json": json.dumps(features, ensure_ascii=False),
            "platt_coefficient": "1.0",
            "platt_intercept": "0.0",
            "threshold": "0.5",
            "selection_report_sha256": _sha256(selection_report),
            "selection_approval_sha256": _sha256(selection_approval),
            "candidate_manifest_sha256": _sha256(candidate_manifest),
        }
        for key, value in metadata.items():
            prop = model.metadata_props.add()
            prop.key = key
            prop.value = value
        onnx.checker.check_model(model)
        onnx.save(model, onnx_path)
        records[task] = {
            "task": task,
            "selected_model_id": model_id,
            "features": features,
            "checkpoint": checkpoint.relative_to(root).as_posix(),
            "checkpoint_sha256": _sha256(checkpoint),
            "onnx_file": onnx_path.relative_to(root).as_posix(),
            "onnx_sha256": _sha256(onnx_path),
            "checker": "PASS",
            "alignment_samples": 1000,
            "raw_max_abs_error": 0.0,
            "calibrated_max_abs_error": 0.0,
            "numeric_alignment": "PASS",
            "platt_coefficient": 1.0,
            "platt_intercept": 0.0,
            "threshold": 0.5,
        }
    manifest = {
        "status": "PASS",
        "scope": PRODUCT_ONNX_SCOPE,
        "candidate_only": True,
        "product_onnx_candidate_complete": True,
        "product_model_complete": False,
        "selection_report": selection_report.relative_to(root).as_posix(),
        "selection_report_sha256": _sha256(selection_report),
        "selection_approval": selection_approval.relative_to(root).as_posix(),
        "selection_approval_sha256": _sha256(selection_approval),
        "candidate_manifest": candidate_manifest.relative_to(root).as_posix(),
        "candidate_manifest_sha256": _sha256(candidate_manifest),
        "selected_models": selected_models,
        "models": records,
    }
    manifest_path = run_root / "model_manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path


def _runtime_validations(root: Path) -> tuple[dict, dict]:
    selected_models = {task: f"software-test-{task}" for task in ["ht", "dm", "heart", "stroke"]}
    manifest_path = _product_onnx_manifest(root, selected_models)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    selection = {
        "status": "PASS",
        "formal_model_selection_complete": True,
        "product_model_complete": False,
        "selection_report": manifest["selection_report"],
        "selection_report_sha256": manifest["selection_report_sha256"],
        "selection_approval": manifest["selection_approval"],
        "selection_approval_sha256": manifest["selection_approval_sha256"],
        "candidate_manifest": manifest["candidate_manifest"],
        "candidate_manifest_sha256": manifest["candidate_manifest_sha256"],
        "selected_models": selected_models,
        "selected_checkpoints": {
            task: {
                "model_id": selected_models[task],
                "path": item["checkpoint"],
                "sha256": item["checkpoint_sha256"],
            }
            for task, item in manifest["models"].items()
        },
    }
    product_onnx = {
        "status": "PASS",
        "product_onnx_candidate_complete": True,
        "product_model_complete": False,
        "manifest": manifest_path.relative_to(root).as_posix(),
        "manifest_sha256": _sha256(manifest_path),
        "selected_models": selected_models,
        "models": manifest["models"],
        "errors": [],
    }
    return selection, product_onnx


def _build_software_test_report(root: Path) -> Path:
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    validation_report = root / "reports" / "post_selection_evidence_report.json"
    validation_approval = root / "docs" / "compliance" / "post_selection_validation_approval.json"
    validation_report.parent.mkdir(parents=True, exist_ok=True)
    validation_approval.parent.mkdir(parents=True, exist_ok=True)
    validation_report.write_text(
        json.dumps({"software_test_only": "post-selection-evidence"}),
        encoding="utf-8",
    )
    validation_approval.write_text(
        json.dumps({"software_test_only": "post-selection-approval"}),
        encoding="utf-8",
    )
    selected_models = {task: f"software-test-{task}" for task in contract["required_tasks"]}
    selection, product_onnx = _runtime_validations(root)
    assert selection["selected_models"] == selected_models
    api_smoke = run_product_candidate_api_smoke(root, selection, product_onnx)
    assert api_smoke["status"] == "PASS", api_smoke
    post_validation = {
        "status": "PASS",
        "post_selection_validation_complete": True,
        "product_model_complete": False,
        "validation_report": validation_report.relative_to(root).as_posix(),
        "validation_report_sha256": _sha256(validation_report),
        "validation_approval": validation_approval.relative_to(root).as_posix(),
        "validation_approval_sha256": _sha256(validation_approval),
        "product_onnx_manifest": product_onnx["manifest"],
        "product_onnx_manifest_sha256": product_onnx["manifest_sha256"],
        "product_api_smoke_report": api_smoke["report"],
        "product_api_smoke_report_sha256": api_smoke["report_sha256"],
        "selected_models": selected_models,
        "software_test_only": True,
    }
    post_path = root / contract["post_selection_validation_path"]
    post_path.parent.mkdir(parents=True, exist_ok=True)
    post_path.write_text(json.dumps(post_validation), encoding="utf-8")
    onnx_manifest = root / product_onnx["manifest"]
    onnx_payload = json.loads(onnx_manifest.read_text(encoding="utf-8"))
    approval = root / "docs" / "compliance" / "rk3568_validation_approval.json"
    thresholds = {
        "min_test_samples_per_task": 1000,
        "max_raw_abs_error": 0.02,
        "max_calibrated_abs_error": 0.02,
        "max_p95_latency_ms": 100.0,
        "max_peak_memory_mb": 512.0,
        "max_temperature_c": 90.0,
        "min_soak_minutes": 30.0,
        "max_inference_failures": 0,
        "min_missingness_scenarios": 1,
    }
    approval.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "scope": contract["scope"],
                "target_platform": "rk3568",
                "approved": True,
                "approved_toolkit_versions": ["2.3.0-SOFTWARE-TEST"],
                "thresholds": thresholds,
                "signed_by": "SOFTWARE-TEST-ONLY",
                "role": "SOFTWARE-TEST-ONLY",
                "signed_at": "2026-01-01",
                "approval_id": "SOFTWARE-TEST-ONLY",
            }
        ),
        encoding="utf-8",
    )
    rk_tasks = {}
    for task, source in onnx_payload["models"].items():
        rknn = root / "deploy" / "product_candidates" / "rknn" / "fixture" / f"{task}.rknn"
        rknn.parent.mkdir(parents=True, exist_ok=True)
        rknn.write_bytes(f"SOFTWARE TEST FIXTURE {task}".encode())
        dataset = (
            root / "artifacts" / "rknn_calibration" / "product" / "fixture" / task / "dataset.txt"
        )
        dataset.parent.mkdir(parents=True, exist_ok=True)
        dataset.write_text("SOFTWARE TEST FIXTURE\n", encoding="utf-8")
        conversion = rknn.with_suffix(".conversion.json")
        quantization = {"enabled": True, "dtype": "asymmetric_quantized-8"}
        conversion.write_text(
            json.dumps(
                {
                    "schema_version": "1.0.0",
                    "status": "CONVERTED_NOT_DEVICE_VALIDATED",
                    "scope": "商业授权中国目标人群正式模型 / RKNN转换候选 / 未实机验收",
                    "target_platform": "rk3568",
                    "product_conversion": True,
                    "candidate_only": True,
                    "product_model_complete": False,
                    "toolkit": "RKNN Toolkit2",
                    "toolkit_version": "2.3.0-SOFTWARE-TEST",
                    "quantization": quantization,
                    "onnx_file": source["onnx_file"],
                    "onnx_sha256": source["onnx_sha256"],
                    "dataset_list_file": dataset.relative_to(root).as_posix(),
                    "dataset_list_sha256": _sha256(dataset),
                    "rknn_file": rknn.relative_to(root).as_posix(),
                    "rknn_sha256": _sha256(rknn),
                    "contains_raw_health_values": False,
                }
            ),
            encoding="utf-8",
        )
        metrics = {
            "test_samples": 1000,
            "raw_max_abs_error": 0.001,
            "calibrated_max_abs_error": 0.001,
            "p95_latency_ms": 10.0,
            "peak_memory_mb": 128.0,
            "max_temperature_c": 60.0,
            "soak_minutes": 30.0,
            "inference_failures": 0,
            "missingness_scenarios": 1,
        }
        evidence = root / "reports" / "rk3568_device" / "fixture" / f"{task}.json"
        evidence.parent.mkdir(parents=True, exist_ok=True)
        measured = {
            "status": "PASS",
            "scope": contract["scope"],
            "task": task,
            "target_platform": "rk3568",
            "hardware_measured": True,
            "simulated": False,
            "runtime_backend": "RKNNLite2",
            "runtime_version": "SOFTWARE-TEST-ONLY",
            "device_identity_sha256": "0" * 64,
            "device_compatible": "rockchip,rk3568",
            "contains_raw_health_values": False,
            "input_sha256": "1" * 64,
            "missingness_input_sha256": "2" * 64,
            "selected_model_id": selected_models[task],
            "onnx_file": source["onnx_file"],
            "onnx_sha256": source["onnx_sha256"],
            "rknn_file": rknn.relative_to(root).as_posix(),
            "rknn_sha256": _sha256(rknn),
            "conversion_manifest": conversion.relative_to(root).as_posix(),
            "conversion_manifest_sha256": _sha256(conversion),
            "rknn_toolkit_version": "2.3.0-SOFTWARE-TEST",
            "quantization": quantization,
            "dataset_list_sha256": _sha256(dataset),
            **metrics,
        }
        evidence.write_text(json.dumps(measured), encoding="utf-8")
        rk_tasks[task] = {
            "task": task,
            "selected_model_id": selected_models[task],
            "onnx_file": source["onnx_file"],
            "onnx_sha256": source["onnx_sha256"],
            "rknn_file": rknn.relative_to(root).as_posix(),
            "rknn_sha256": _sha256(rknn),
            "conversion_manifest": conversion.relative_to(root).as_posix(),
            "conversion_manifest_sha256": _sha256(conversion),
            "device_evidence": evidence.relative_to(root).as_posix(),
            "device_evidence_sha256": _sha256(evidence),
            **metrics,
        }
    rk_report = root / "reports" / "rk3568_validation.json"
    rk_report.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "scope": contract["scope"],
                "status": "PASS",
                "target_platform": "rk3568",
                "hardware_measured": True,
                "simulated": False,
                "candidate_only": True,
                "hardware_validation_complete": True,
                "product_model_complete": False,
                "selected_models": selected_models,
                "product_onnx_manifest": onnx_manifest.relative_to(root).as_posix(),
                "product_onnx_manifest_sha256": _sha256(onnx_manifest),
                "approval": approval.relative_to(root).as_posix(),
                "approval_sha256": _sha256(approval),
                "tasks": rk_tasks,
            }
        ),
        encoding="utf-8",
    )
    artifacts = []
    for role in contract["required_artifact_roles"]:
        path = (
            rk_report
            if role == "rk3568_hardware_validation_report"
            else root / "evidence" / f"{role}.md"
        )
        if path != rk_report:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("SOFTWARE TEST ONLY\n", encoding="utf-8")
        artifacts.append(
            {
                "role": role,
                "path": path.relative_to(root).as_posix(),
                "sha256": _sha256(path),
                "scope": contract["scope"],
                "product_evidence": True,
            }
        )
    report = {
        "schema_version": contract["schema_version"],
        "scope": contract["scope"],
        "status": "PASS",
        "product_model": True,
        "post_selection_validation": post_path.relative_to(root).as_posix(),
        "post_selection_validation_sha256": _sha256(post_path),
        "post_selection_evidence_report": validation_report.relative_to(root).as_posix(),
        "post_selection_evidence_report_sha256": _sha256(validation_report),
        "post_selection_approval": validation_approval.relative_to(root).as_posix(),
        "post_selection_approval_sha256": _sha256(validation_approval),
        "product_onnx_manifest": onnx_manifest.relative_to(root).as_posix(),
        "product_onnx_manifest_sha256": _sha256(onnx_manifest),
        "product_api_smoke_report": api_smoke["report"],
        "product_api_smoke_report_sha256": api_smoke["report_sha256"],
        "rk3568_validation_report": rk_report.relative_to(root).as_posix(),
        "rk3568_validation_report_sha256": _sha256(rk_report),
        "selected_models": selected_models,
        "tasks": contract["required_tasks"],
        "checks": {name: True for name in contract["required_checks"]},
        "artifacts": artifacts,
        "final_attestation": {
            "approved": True,
            "signed_by": "SOFTWARE-TEST-ONLY",
            "role": "SOFTWARE-TEST-ONLY",
            "signed_at": "2026-01-01",
            "approval_id": "SOFTWARE-TEST-ONLY",
            "no_fabricated_data_or_evidence": True,
        },
    }
    report_path = root / "reports" / "product_acceptance.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    return report_path


_SOFTWARE_TEST_TEMPLATE: Path | None = None


def _software_test_report(root: Path) -> Path:
    """Give every mutation test an isolated copy of one expensive software fixture."""
    if _SOFTWARE_TEST_TEMPLATE is None:
        return _build_software_test_report(root)
    shutil.copytree(_SOFTWARE_TEST_TEMPLATE, root, dirs_exist_ok=True)
    return root / "reports" / "product_acceptance.json"


@pytest.fixture(scope="session", autouse=True)
def _software_test_template(tmp_path_factory: pytest.TempPathFactory):
    global _SOFTWARE_TEST_TEMPLATE
    template = tmp_path_factory.mktemp("product-acceptance-template")
    _build_software_test_report(template)
    _SOFTWARE_TEST_TEMPLATE = template
    try:
        yield
    finally:
        _SOFTWARE_TEST_TEMPLATE = None


def test_failed_product_data_gate_keeps_acceptance_blocked(tmp_path: Path) -> None:
    result = check_product_acceptance(
        {
            "status": "BLOCKED",
            "product_training_allowed": False,
            "errors": ["SOFTWARE TEST BLOCK"],
        },
        root=tmp_path,
        report_path=tmp_path / "missing.json",
        contract_path=CONTRACT,
    )
    assert result["status"] == "BLOCKED"
    assert result["product_training_allowed"] is False


def test_complete_software_only_acceptance_structure_passes(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    assert result["status"] == "PASS"


def test_final_acceptance_rejects_rk3568_evidence_tampering(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    rk_report = json.loads(
        (tmp_path / payload["rk3568_validation_report"]).read_text(encoding="utf-8")
    )
    evidence = tmp_path / rk_report["tasks"]["ht"]["device_evidence"]
    evidence.write_text("{}", encoding="utf-8")
    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    assert result["status"] == "BLOCKED"
    assert any("RK3568" in error for error in result["errors"])


def test_final_acceptance_rejects_unapproved_rknn_toolkit_version(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    rk_path = tmp_path / payload["rk3568_validation_report"]
    rk = json.loads(rk_path.read_text(encoding="utf-8"))
    task = rk["tasks"]["ht"]
    conversion_path = tmp_path / task["conversion_manifest"]
    conversion = json.loads(conversion_path.read_text(encoding="utf-8"))
    conversion["toolkit_version"] = "UNAPPROVED-SOFTWARE-TEST"
    conversion_path.write_text(json.dumps(conversion), encoding="utf-8")
    task["conversion_manifest_sha256"] = _sha256(conversion_path)
    evidence_path = tmp_path / task["device_evidence"]
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    evidence["conversion_manifest_sha256"] = _sha256(conversion_path)
    evidence["rknn_toolkit_version"] = "UNAPPROVED-SOFTWARE-TEST"
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
    task["device_evidence_sha256"] = _sha256(evidence_path)
    rk_path.write_text(json.dumps(rk), encoding="utf-8")
    payload["rk3568_validation_report_sha256"] = _sha256(rk_path)
    for artifact in payload["artifacts"]:
        if artifact["role"] == "rk3568_hardware_validation_report":
            artifact["sha256"] = _sha256(rk_path)
    report.write_text(json.dumps(payload), encoding="utf-8")
    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    assert result["status"] == "BLOCKED"
    assert any("Toolkit2" in error for error in result["errors"])


def test_tampered_acceptance_artifact_is_rejected(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    first = tmp_path / payload["artifacts"][0]["path"]
    first.write_text("TAMPERED SOFTWARE TEST\n", encoding="utf-8")
    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    assert result["status"] == "BLOCKED"
    assert any("hash 不匹配" in error for error in result["errors"])


def test_engineering_or_demo_artifact_cannot_satisfy_product_role(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    first_item = payload["artifacts"][0]
    old_path = tmp_path / first_item["path"]
    excluded_path = tmp_path / "evidence" / "nhanes_engineering_baseline.md"
    old_path.replace(excluded_path)
    first_item["path"] = excluded_path.relative_to(tmp_path).as_posix()
    first_item["sha256"] = _sha256(excluded_path)
    report.write_text(json.dumps(payload), encoding="utf-8")

    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    assert result["status"] == "BLOCKED"
    assert any("被排除的工程/demo" in error for error in result["errors"])


def test_one_artifact_path_cannot_fill_multiple_product_roles(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    payload["artifacts"][1]["path"] = payload["artifacts"][0]["path"]
    payload["artifacts"][1]["sha256"] = payload["artifacts"][0]["sha256"]
    report.write_text(json.dumps(payload), encoding="utf-8")

    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    assert result["status"] == "BLOCKED"
    assert any("复用了同一证据路径" in error for error in result["errors"])


def test_artifact_scope_and_product_evidence_are_required(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    payload["artifacts"][0].pop("scope")
    payload["artifacts"][1]["product_evidence"] = False
    report.write_text(json.dumps(payload), encoding="utf-8")

    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    assert result["status"] == "BLOCKED"
    assert any("scope 不匹配" in error for error in result["errors"])
    assert any("product_evidence=true" in error for error in result["errors"])


def test_final_acceptance_rejects_post_selection_evidence_tampering(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    upstream = tmp_path / payload["post_selection_evidence_report"]
    upstream.write_text("TAMPERED SOFTWARE TEST\n", encoding="utf-8")

    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )

    assert result["status"] == "BLOCKED"
    assert any("上线前证据报告 SHA256 不匹配" in error for error in result["errors"])


def test_final_acceptance_rejects_selected_model_mismatch(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    payload["selected_models"]["ht"] = "different-model"
    report.write_text(json.dumps(payload), encoding="utf-8")

    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )

    assert result["status"] == "BLOCKED"
    assert any("所选模型与已通过上线前验证不一致" in error for error in result["errors"])


def test_final_acceptance_rejects_product_onnx_tampering(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    manifest = json.loads((tmp_path / payload["product_onnx_manifest"]).read_text(encoding="utf-8"))
    onnx_path = tmp_path / manifest["models"]["ht"]["onnx_file"]
    onnx_path.write_bytes(onnx_path.read_bytes() + b"TAMPERED")

    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )

    assert result["status"] == "BLOCKED"
    assert any("产品 ONNX SHA256 不匹配" in error for error in result["errors"])


def test_final_acceptance_rejects_product_api_smoke_tampering(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    smoke_path = tmp_path / payload["product_api_smoke_report"]
    smoke = json.loads(smoke_path.read_text(encoding="utf-8"))
    smoke["checks"]["unknown_field_rejected"] = False
    smoke_path.write_text(json.dumps(smoke), encoding="utf-8")

    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )

    assert result["status"] == "BLOCKED"
    assert any("产品候选 API 烟雾报告" in error for error in result["errors"])


def test_final_acceptance_rejects_swapped_product_api_smoke_binding(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    original = tmp_path / payload["product_api_smoke_report"]
    replacement = (
        tmp_path / "artifacts" / "product_api_smoke" / "replacement" / "api_smoke_report.json"
    )
    replacement.parent.mkdir(parents=True, exist_ok=True)
    replacement.write_bytes(original.read_bytes())
    payload["product_api_smoke_report"] = replacement.relative_to(tmp_path).as_posix()
    payload["product_api_smoke_report_sha256"] = _sha256(replacement)
    report.write_text(json.dumps(payload), encoding="utf-8")

    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )

    assert result["status"] == "BLOCKED"
    assert any("候选 API 证据不一致" in error for error in result["errors"])


def test_final_acceptance_requires_formal_product_onnx_path(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    manifest_path = tmp_path / payload["product_onnx_manifest"]
    engineering_path = tmp_path / "deploy" / "onnx" / "model_manifest.json"
    engineering_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.replace(engineering_path)
    payload["product_onnx_manifest"] = engineering_path.relative_to(tmp_path).as_posix()
    payload["product_onnx_manifest_sha256"] = _sha256(engineering_path)
    report.write_text(json.dumps(payload), encoding="utf-8")

    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )

    assert result["status"] == "BLOCKED"
    assert any("不在正式部署候选目录" in error for error in result["errors"])


def test_final_acceptance_rejects_rehashed_onnx_metadata_tampering(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    manifest_path = tmp_path / payload["product_onnx_manifest"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    onnx_path = tmp_path / manifest["models"]["ht"]["onnx_file"]
    model = onnx.load(onnx_path)
    metadata = {prop.key: prop for prop in model.metadata_props}
    metadata["selected_model_id"].value = "attacker-replacement"
    onnx.save(model, onnx_path)
    manifest["models"]["ht"]["onnx_sha256"] = _sha256(onnx_path)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    payload["product_onnx_manifest_sha256"] = _sha256(manifest_path)
    report.write_text(json.dumps(payload), encoding="utf-8")

    result = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )

    assert result["status"] == "BLOCKED"
    assert any("metadata selected_model_id 不匹配" in error for error in result["errors"])


def test_product_release_is_blocked_before_final_acceptance(tmp_path: Path) -> None:
    result = promote_product_release(
        tmp_path,
        {
            "status": "BLOCKED",
            "product_training_allowed": False,
            "product_model_complete": False,
            "errors": ["SOFTWARE TEST: final acceptance absent"],
        },
        tmp_path / "reports" / "product_acceptance.json",
    )

    assert result["status"] == "BLOCKED"
    assert result["product_release_complete"] is False
    assert result["product_model_complete"] is False
    assert not (tmp_path / "deploy" / "product_releases").exists()
    assert not (tmp_path / "artifacts" / "product_release_staging").exists()


def test_product_release_is_atomic_and_idempotent(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    acceptance = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    first = promote_product_release(tmp_path, acceptance, report)
    assert first["status"] == "PASS", first
    assert first["product_release_complete"] is True
    assert first["product_model_complete"] is True
    release_manifest = tmp_path / first["release_manifest"]
    first_hash = _sha256(release_manifest)
    release_payload = json.loads(release_manifest.read_text(encoding="utf-8"))
    assert (
        release_payload["source_product_api_smoke_report"] == acceptance["product_api_smoke_report"]
    )
    assert (
        release_payload["source_product_api_smoke_report_sha256"]
        == acceptance["product_api_smoke_report_sha256"]
    )

    second = promote_product_release(tmp_path, acceptance, report)
    assert second["status"] == "PASS"
    assert second["release_id"] == first["release_id"]
    assert _sha256(release_manifest) == first_hash
    verified = verify_product_release(tmp_path, release_manifest, acceptance)
    assert verified["status"] == "PASS"
    assert len(list((tmp_path / "deploy" / "product_releases").iterdir())) == 1


def test_product_release_rejects_post_release_api_smoke_tampering(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    acceptance = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    released = promote_product_release(tmp_path, acceptance, report)
    assert released["status"] == "PASS", released
    api_smoke_path = tmp_path / acceptance["product_api_smoke_report"]
    api_smoke_path.write_text("TAMPERED AFTER RELEASE\n", encoding="utf-8")

    result = verify_product_release(
        tmp_path,
        tmp_path / released["release_manifest"],
        acceptance,
    )

    assert result["status"] == "BLOCKED"
    assert any("候选 API 烟雾证据已变化" in error for error in result["errors"])


def test_product_release_rejects_post_acceptance_onnx_tampering(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    acceptance = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    manifest = json.loads(
        (tmp_path / acceptance["product_onnx_manifest"]).read_text(encoding="utf-8")
    )
    onnx_path = tmp_path / manifest["models"]["ht"]["onnx_file"]
    onnx_path.write_bytes(onnx_path.read_bytes() + b"TAMPERED AFTER ACCEPTANCE")

    result = promote_product_release(tmp_path, acceptance, report)

    assert result["status"] == "BLOCKED"
    assert result["product_release_complete"] is False
    assert not (tmp_path / "deploy" / "product_releases").exists()


def test_product_release_rejects_engineering_or_demo_source_even_with_rehashed_claim(
    tmp_path: Path,
) -> None:
    report = _software_test_report(tmp_path)
    acceptance = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    onnx_manifest = tmp_path / acceptance["product_onnx_manifest"]
    manifest = json.loads(onnx_manifest.read_text(encoding="utf-8"))
    manifest["selection_report"] = "reports/nhanes_engineering_baseline.json"
    onnx_manifest.write_text(json.dumps(manifest), encoding="utf-8")
    report_payload = json.loads(report.read_text(encoding="utf-8"))
    report_payload["product_onnx_manifest_sha256"] = _sha256(onnx_manifest)
    report.write_text(json.dumps(report_payload), encoding="utf-8")
    forged_validation = {
        **acceptance,
        "acceptance_report_sha256": _sha256(report),
        "product_onnx_manifest_sha256": _sha256(onnx_manifest),
    }

    result = promote_product_release(tmp_path, forged_validation, report)

    assert result["status"] == "BLOCKED"
    assert any("工程或 Demo" in error for error in result["errors"])
    assert not (tmp_path / "deploy" / "product_releases").exists()


def test_product_candidate_api_smoke_is_blocked_before_onnx_gate(tmp_path: Path) -> None:
    result = run_product_candidate_api_smoke(
        tmp_path,
        {"status": "BLOCKED", "formal_model_selection_complete": False},
        {"status": "BLOCKED", "product_onnx_candidate_complete": False},
    )

    assert result["status"] == "BLOCKED"
    assert result["product_api_smoke_complete"] is False
    assert result["product_model_complete"] is False
    assert not (tmp_path / "artifacts" / "product_api_smoke").exists()


def test_product_candidate_api_smoke_is_live_bound_and_idempotent(tmp_path: Path) -> None:
    selection, product_onnx = _runtime_validations(tmp_path)
    first = run_product_candidate_api_smoke(tmp_path, selection, product_onnx)

    assert first["status"] == "PASS"
    assert first["product_api_smoke_complete"] is True
    assert first["product_model_complete"] is False
    assert all(first["checks"].values())
    report = tmp_path / first["report"]
    report_text = report.read_text(encoding="utf-8")
    assert '"age": 45' not in report_text
    first_hash = _sha256(report)

    second = run_product_candidate_api_smoke(tmp_path, selection, product_onnx)
    assert second["status"] == "PASS"
    assert _sha256(report) == first_hash


def test_product_candidate_api_smoke_rejects_rewritten_report(tmp_path: Path) -> None:
    selection, product_onnx = _runtime_validations(tmp_path)
    result = run_product_candidate_api_smoke(tmp_path, selection, product_onnx)
    report = tmp_path / result["report"]
    payload = json.loads(report.read_text(encoding="utf-8"))
    payload["checks"]["unknown_field_rejected"] = False
    report.write_text(json.dumps(payload), encoding="utf-8")

    verified = verify_product_candidate_api_smoke(
        tmp_path,
        report,
        selection,
        product_onnx,
    )

    assert verified["status"] == "BLOCKED"
    assert verified["product_api_smoke_complete"] is False


def test_product_release_api_is_blocked_before_final_acceptance(tmp_path: Path) -> None:
    result = run_product_release_api_smoke(
        tmp_path,
        tmp_path / "deploy" / "product_releases" / "missing" / "release_manifest.json",
        {
            "status": "BLOCKED",
            "product_model_complete": False,
            "errors": ["SOFTWARE TEST: no final acceptance"],
        },
    )

    assert result["status"] == "BLOCKED"
    assert result["product_release_api_smoke_complete"] is False
    assert result["product_model_complete"] is False


def test_product_release_api_loads_only_verified_release(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    acceptance = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    release = promote_product_release(tmp_path, acceptance, report)
    release_manifest = tmp_path / release["release_manifest"]

    result = run_product_release_api_smoke(tmp_path, release_manifest, acceptance)

    assert result["status"] == "PASS"
    assert result["product_release_api_smoke_complete"] is True
    assert result["product_model_complete"] is True
    assert result["contains_raw_health_values"] is False
    assert all(result["checks"].values())
    runtime = ProductReleaseRuntime(tmp_path, release_manifest, acceptance)
    prediction = runtime.predict([HealthInput(age=45, gender=1)])[0]
    assert prediction["candidate_only"] is False
    assert prediction["product_model_complete"] is True
    assert set(prediction["risks"]) == {"ht", "dm", "heart", "stroke"}


def test_product_release_api_rejects_release_onnx_tampering(tmp_path: Path) -> None:
    report = _software_test_report(tmp_path)
    acceptance = check_product_acceptance(
        {"status": "PASS", "product_training_allowed": True, "errors": []},
        root=tmp_path,
        report_path=report,
        contract_path=CONTRACT,
    )
    release = promote_product_release(tmp_path, acceptance, report)
    release_manifest = tmp_path / release["release_manifest"]
    payload = json.loads(release_manifest.read_text(encoding="utf-8"))
    onnx_path = tmp_path / payload["models"]["ht"]["onnx_file"]
    onnx_path.write_bytes(onnx_path.read_bytes() + b"TAMPERED RELEASE")

    result = run_product_release_api_smoke(tmp_path, release_manifest, acceptance)

    assert result["status"] == "BLOCKED"
    assert result["product_release_api_smoke_complete"] is False
    assert result["product_model_complete"] is False
