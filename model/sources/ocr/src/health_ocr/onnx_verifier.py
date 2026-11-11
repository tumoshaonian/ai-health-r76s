from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import onnx
import onnxruntime as ort

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "configs" / "onnx_alignment_contract.schema.json"
SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")
SAFE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,128}$")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("json_root_must_be_object")
    return value


def _safe_file(root: Path, value: Path | str) -> Path | None:
    resolved_root = root.resolve()
    candidate = (resolved_root / Path(value)).resolve()
    if resolved_root not in candidate.parents or not candidate.is_file():
        return None
    return candidate


def _shape_matches(actual: list[Any], expected: list[Any]) -> bool:
    if len(actual) != len(expected):
        return False
    return all(
        expected_dimension is None
        or isinstance(expected_dimension, str)
        or actual_dimension == expected_dimension
        for actual_dimension, expected_dimension in zip(actual, expected, strict=True)
    )


def _tensor_contracts(value: object) -> dict[str, dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise ValueError("tensor_contracts_missing")
    result: dict[str, dict[str, Any]] = {}
    for record in value:
        if not isinstance(record, dict) or not isinstance(record.get("name"), str):
            raise ValueError("tensor_contract_invalid")
        name = str(record["name"])
        if name in result:
            raise ValueError("tensor_contract_name_duplicate")
        np.dtype(str(record.get("dtype", "")))
        model_shape = record.get("model_shape")
        sample_shape = record.get("sample_shape")
        if (
            not isinstance(model_shape, list)
            or not isinstance(sample_shape, list)
            or not sample_shape
            or any(not isinstance(item, int) or item <= 0 for item in sample_shape)
            or not _shape_matches(sample_shape, model_shape)
        ):
            raise ValueError("tensor_contract_shape_invalid")
        result[name] = record
    return result


def verify_onnx_alignment(
    model_path: Path,
    contract_path: Path,
    *,
    root: Path = ROOT,
    schema_path: Path = SCHEMA_PATH,
) -> dict[str, Any]:
    errors: list[str] = []
    case_results: list[dict[str, Any]] = []
    safe_model = _safe_file(root, model_path)
    safe_contract = _safe_file(root, contract_path)
    if safe_model is None:
        errors.append("onnx_model_missing_or_unsafe")
    if safe_contract is None:
        errors.append("onnx_contract_missing_or_unsafe")
    try:
        schema = _load_object(schema_path)
        contract = _load_object(safe_contract) if safe_contract else {}
    except (OSError, ValueError, json.JSONDecodeError):
        schema = {}
        contract = {}
        errors.append("onnx_contract_or_schema_invalid")
    required_fields = schema.get("required_fields", [])
    if not isinstance(required_fields, list) or any(
        field not in contract for field in required_fields
    ):
        errors.append("onnx_contract_required_fields_missing")
    if contract.get("schema_version") != schema.get("schema_version"):
        errors.append("onnx_contract_schema_unsupported")
    candidate_id = contract.get("source_candidate_id")
    if not isinstance(candidate_id, str) or not SAFE_ID_PATTERN.fullmatch(candidate_id):
        errors.append("source_candidate_id_invalid")
    for field in ("source_candidate_sha256", "onnx_sha256"):
        if not SHA256_PATTERN.fullmatch(str(contract.get(field, ""))):
            errors.append(f"{field}_invalid")
    if contract.get("formal_data_used") is not True:
        errors.append("formal_alignment_data_not_declared")
    if contract.get("product_acceptance_evidence") is not True:
        errors.append("alignment_contract_not_product_evidence")
    if safe_model is not None:
        maximum_model_bytes = int(schema.get("maximum_model_bytes", 0))
        if maximum_model_bytes <= 0 or safe_model.stat().st_size > maximum_model_bytes:
            errors.append("onnx_model_size_invalid")
        elif _sha256(safe_model) != str(contract.get("onnx_sha256", "")):
            errors.append("onnx_model_hash_mismatch")
    try:
        inputs = _tensor_contracts(contract.get("inputs"))
        outputs = _tensor_contracts(contract.get("outputs"))
    except (TypeError, ValueError):
        inputs = {}
        outputs = {}
        errors.append("onnx_tensor_contract_invalid")
    model: onnx.ModelProto | None = None
    if safe_model is not None and "onnx_model_size_invalid" not in errors:
        try:
            model = onnx.load_model(safe_model, load_external_data=False)
            if any(
                initializer.data_location == onnx.TensorProto.EXTERNAL
                or initializer.external_data
                for initializer in model.graph.initializer
            ):
                errors.append("onnx_external_tensor_data_forbidden")
            maximum_nodes = int(schema.get("maximum_graph_nodes", 0))
            if maximum_nodes <= 0 or len(model.graph.node) > maximum_nodes:
                errors.append("onnx_graph_node_count_invalid")
            onnx.checker.check_model(model)
        except Exception:  # noqa: BLE001 - malformed third-party model must fail closed
            errors.append("onnx_model_parse_or_checker_failed")
    session: ort.InferenceSession | None = None
    if model is not None and not errors:
        try:
            options = ort.SessionOptions()
            options.intra_op_num_threads = 1
            options.inter_op_num_threads = 1
            options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
            session = ort.InferenceSession(
                str(safe_model),
                sess_options=options,
                providers=["CPUExecutionProvider"],
            )
            runtime_inputs = {item.name: item for item in session.get_inputs()}
            runtime_outputs = {item.name: item for item in session.get_outputs()}
            if set(runtime_inputs) != set(inputs):
                errors.append("onnx_input_names_mismatch")
            if set(runtime_outputs) != set(outputs):
                errors.append("onnx_output_names_mismatch")
            for name, record in inputs.items():
                runtime = runtime_inputs.get(name)
                if runtime is not None and not _shape_matches(
                    list(runtime.shape), list(record["model_shape"])
                ):
                    errors.append(f"onnx_input_shape_mismatch:{name}")
            for name, record in outputs.items():
                runtime = runtime_outputs.get(name)
                if runtime is not None and not _shape_matches(
                    list(runtime.shape), list(record["model_shape"])
                ):
                    errors.append(f"onnx_output_shape_mismatch:{name}")
        except Exception:  # noqa: BLE001 - runtime load failures must be reported, not crash
            errors.append("onnx_runtime_session_failed")
    thresholds = contract.get("thresholds")
    try:
        absolute_max = float(thresholds["absolute_error_max"])
        relative_max = float(thresholds["relative_error_max"])
        if absolute_max < 0 or relative_max < 0:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        absolute_max = -1.0
        relative_max = -1.0
        errors.append("onnx_alignment_thresholds_invalid")
    cases = contract.get("cases")
    if not isinstance(cases, list) or not cases:
        errors.append("onnx_alignment_cases_missing")
        cases = []
    forbidden_prefixes = tuple(schema.get("forbidden_case_path_prefixes", []))
    maximum_case_bytes = int(schema.get("maximum_case_bytes", 0))
    maximum_elements = int(schema.get("maximum_tensor_elements_per_case", 0))
    seen_case_ids: set[str] = set()
    for record in cases:
        case_errors: list[str] = []
        if not isinstance(record, dict):
            errors.append("onnx_alignment_case_invalid")
            continue
        case_id = str(record.get("case_id", ""))
        if not SAFE_ID_PATTERN.fullmatch(case_id) or case_id in seen_case_ids:
            case_errors.append("case_id_invalid_or_duplicate")
        seen_case_ids.add(case_id)
        relative = str(record.get("path", "")).replace("\\", "/")
        if any(relative.startswith(prefix) for prefix in forbidden_prefixes):
            case_errors.append("case_path_forbidden")
        case_path = _safe_file(root, relative)
        expected_hash = str(record.get("sha256", ""))
        if case_path is None:
            case_errors.append("case_file_missing_or_unsafe")
        elif (
            maximum_case_bytes <= 0
            or case_path.stat().st_size > maximum_case_bytes
            or not SHA256_PATTERN.fullmatch(expected_hash)
            or _sha256(case_path) != expected_hash
        ):
            case_errors.append("case_size_or_hash_invalid")
        maximum_absolute = 0.0
        maximum_relative = 0.0
        if session is not None and case_path is not None and not case_errors:
            try:
                with np.load(case_path, allow_pickle=False) as arrays:
                    expected_keys = {
                        *(f"input__{name}" for name in inputs),
                        *(f"output__{name}" for name in outputs),
                    }
                    if set(arrays.files) != expected_keys:
                        raise ValueError("case_array_keys_mismatch")
                    element_count = sum(int(arrays[key].size) for key in arrays.files)
                    if maximum_elements <= 0 or element_count > maximum_elements:
                        raise ValueError("case_tensor_elements_exceeded")
                    feed: dict[str, np.ndarray[Any, Any]] = {}
                    for name, tensor in inputs.items():
                        array = arrays[f"input__{name}"]
                        if (
                            array.dtype != np.dtype(tensor["dtype"])
                            or list(array.shape) != list(tensor["sample_shape"])
                        ):
                            raise ValueError("case_input_contract_mismatch")
                        feed[name] = array
                    actual_outputs = session.run(list(outputs), feed)
                    for name, actual in zip(outputs, actual_outputs, strict=True):
                        expected = arrays[f"output__{name}"]
                        tensor = outputs[name]
                        if (
                            actual.dtype != np.dtype(tensor["dtype"])
                            or expected.dtype != np.dtype(tensor["dtype"])
                            or actual.shape != expected.shape
                        ):
                            raise ValueError("case_output_contract_mismatch")
                        if np.issubdtype(actual.dtype, np.number):
                            difference = np.abs(actual.astype(np.float64) - expected)
                            case_absolute = float(np.max(difference, initial=0.0))
                            denominator = np.maximum(np.abs(expected), 1e-12)
                            case_relative = float(
                                np.max(difference / denominator, initial=0.0)
                            )
                            maximum_absolute = max(maximum_absolute, case_absolute)
                            maximum_relative = max(maximum_relative, case_relative)
                        elif not np.array_equal(actual, expected):
                            raise ValueError("case_non_numeric_output_mismatch")
                if maximum_absolute > absolute_max or maximum_relative > relative_max:
                    case_errors.append("case_alignment_threshold_exceeded")
            except Exception:  # noqa: BLE001 - untrusted NPZ and runtime errors fail closed
                case_errors.append("case_load_or_inference_failed")
        if case_errors:
            errors.extend(f"case:{case_id}:{error}" for error in case_errors)
        case_results.append(
            {
                "case_id": case_id,
                "status": "PASS" if not case_errors and session is not None else "FAIL",
                "maximum_absolute_error": maximum_absolute,
                "maximum_relative_error": maximum_relative,
            }
        )
    passed = not errors and bool(case_results) and all(
        result["status"] == "PASS" for result in case_results
    )
    return {
        "onnx_alignment_verified": passed,
        "errors": sorted(set(errors)),
        "source_candidate_id": candidate_id,
        "onnx_sha256": _sha256(safe_model) if safe_model else None,
        "case_count": len(case_results),
        "case_results": case_results,
        "formal_product_acceptance_evidence": False,
        "note": "ONNX alignment is one release input and is not final product acceptance.",
    }
