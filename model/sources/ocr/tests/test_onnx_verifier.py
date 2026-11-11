from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper

from health_ocr.onnx_verifier import verify_onnx_alignment

ROOT = Path(__file__).resolve().parents[1]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_identity_model(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    graph = helper.make_graph(
        [helper.make_node("Identity", ["input"], ["output"])],
        "UNIT_TEST_ONLY",
        [helper.make_tensor_value_info("input", TensorProto.FLOAT, [None, 2])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [None, 2])],
    )
    model = helper.make_model(
        graph,
        producer_name="UNIT_TEST_ONLY_NOT_A_PRODUCT_MODEL",
        opset_imports=[helper.make_opsetid("", 18)],
    )
    model.ir_version = 10
    onnx.save_model(model, path)


def _write_fixture(root: Path, *, synthetic_case: bool = False) -> tuple[Path, Path, Path]:
    model = root / "deploy" / "onnx" / "unit-test.onnx"
    _write_identity_model(model)
    case_folder = "synthetic" if synthetic_case else "processed/onnx_alignment"
    case = root / "data" / case_folder / "case-001.npz"
    case.parent.mkdir(parents=True, exist_ok=True)
    values = np.array([[1.25, -2.5]], dtype=np.float32)
    np.savez(case, input__input=values, output__output=values)
    contract = root / "configs" / "onnx_alignment_contract.json"
    contract.parent.mkdir(parents=True, exist_ok=True)
    contract.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "source_candidate_id": "UNIT-TEST-CANDIDATE",
                "source_candidate_sha256": hashlib.sha256(b"UNIT_TEST_ONLY").hexdigest(),
                "onnx_sha256": _sha256(model),
                "formal_data_used": True,
                "product_acceptance_evidence": True,
                "inputs": [
                    {
                        "name": "input",
                        "dtype": "float32",
                        "model_shape": [None, 2],
                        "sample_shape": [1, 2],
                    }
                ],
                "outputs": [
                    {
                        "name": "output",
                        "dtype": "float32",
                        "model_shape": [None, 2],
                        "sample_shape": [1, 2],
                    }
                ],
                "thresholds": {
                    "absolute_error_max": 0.000001,
                    "relative_error_max": 0.000001,
                },
                "cases": [
                    {
                        "case_id": "UNIT-TEST-CASE-001",
                        "path": case.relative_to(root).as_posix(),
                        "sha256": _sha256(case),
                    }
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return model, contract, case


def _verify(root: Path, model: Path, contract: Path) -> dict[str, object]:
    return verify_onnx_alignment(
        model,
        contract,
        root=root,
        schema_path=ROOT / "configs" / "onnx_alignment_contract.schema.json",
    )


def test_hash_bound_onnx_runtime_alignment_passes_without_claiming_final_acceptance(
    tmp_path: Path,
) -> None:
    model, contract, _ = _write_fixture(tmp_path)
    result = _verify(tmp_path, model, contract)
    assert result["onnx_alignment_verified"] is True
    assert result["formal_product_acceptance_evidence"] is False
    assert result["case_count"] == 1
    assert result["case_results"][0]["status"] == "PASS"


def test_onnx_verifier_rejects_model_and_case_tampering(tmp_path: Path) -> None:
    model, contract, case = _write_fixture(tmp_path)
    model.write_bytes(model.read_bytes() + b"TAMPERED")
    result = _verify(tmp_path, model, contract)
    assert result["onnx_alignment_verified"] is False
    assert "onnx_model_hash_mismatch" in result["errors"]

    model, contract, case = _write_fixture(tmp_path)
    case.write_bytes(case.read_bytes() + b"TAMPERED")
    result = _verify(tmp_path, model, contract)
    assert result["onnx_alignment_verified"] is False
    assert any("case_size_or_hash_invalid" in error for error in result["errors"])


def test_onnx_verifier_rejects_synthetic_alignment_cases(tmp_path: Path) -> None:
    model, contract, _ = _write_fixture(tmp_path, synthetic_case=True)
    result = _verify(tmp_path, model, contract)
    assert result["onnx_alignment_verified"] is False
    assert any("case_path_forbidden" in error for error in result["errors"])


def test_onnx_verifier_rejects_wrong_tensor_shape(tmp_path: Path) -> None:
    model, contract, case = _write_fixture(tmp_path)
    wrong = np.array([[1.0, 2.0, 3.0]], dtype=np.float32)
    np.savez(case, input__input=wrong, output__output=wrong)
    payload = json.loads(contract.read_text(encoding="utf-8"))
    payload["cases"][0]["sha256"] = _sha256(case)
    contract.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    result = _verify(tmp_path, model, contract)
    assert result["onnx_alignment_verified"] is False
    assert any("case_load_or_inference_failed" in error for error in result["errors"])
