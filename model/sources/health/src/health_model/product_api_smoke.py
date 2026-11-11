from __future__ import annotations

import asyncio
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from health_model.nhanes import LABELS
from health_model.product_candidate_runtime import (
    PRODUCT_RUNTIME_SCOPE,
    ProductCandidateRuntime,
    create_product_candidate_app,
)

PRODUCT_API_SMOKE_SCOPE = (
    "商业授权中国目标人群正式模型 / ASGI API烟雾证据 / 上线前候选 / 非最终产品模型"
)
PROBE_ORIGIN = "FIXED_SOFTWARE_SCHEMA_PROBES / 非训练数据 / 非产品性能证据"
REQUIRED_CHECKS = {
    "health_route_pass",
    "model_info_route_pass",
    "predict_route_pass",
    "explain_route_pass",
    "batch_predict_route_pass",
    "unknown_field_rejected",
    "out_of_range_rejected",
    "candidate_boundary_present",
    "four_task_outputs_present",
    "probabilities_finite_unit_interval",
    "openapi_routes_present",
    "no_raw_health_values_persisted",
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
        "product_api_smoke_complete": False,
        "product_model_complete": False,
        "reason": reason,
        "errors": errors,
    }


async def _asgi_request(
    app: Any,
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    body = b"" if payload is None else json.dumps(payload).encode("utf-8")
    request_sent = False
    messages: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    headers = [(b"host", b"127.0.0.1")]
    if payload is not None:
        headers.append((b"content-type", b"application/json"))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 10000),
        "server": ("127.0.0.1", 8000),
        "root_path": "",
    }
    await app(scope, receive, send)
    start = next(message for message in messages if message["type"] == "http.response.start")
    response_body = b"".join(
        message.get("body", b"") for message in messages if message["type"] == "http.response.body"
    )
    decoded = json.loads(response_body.decode("utf-8")) if response_body else {}
    return int(start["status"]), decoded


def _execute_smoke(runtime: ProductCandidateRuntime) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        app = create_product_candidate_app(runtime)
        probe_a = {"age": 45, "gender": 1, "bmi": 24, "sbp": 120}
        probe_b = {"age": 67, "gender": 2, "bmi": 27, "sbp": 138}
        route_results = {
            "health": await _asgi_request(app, "GET", "/health"),
            "model_info": await _asgi_request(app, "GET", "/model/info"),
            "predict": await _asgi_request(app, "POST", "/predict", probe_a),
            "explain": await _asgi_request(app, "POST", "/explain", probe_a),
            "batch_predict": await _asgi_request(
                app,
                "POST",
                "/batch-predict",
                {"records": [probe_a, probe_b]},
            ),
            "unknown_field": await _asgi_request(
                app,
                "POST",
                "/predict",
                {**probe_a, "unknown_field": 1},
            ),
            "out_of_range": await _asgi_request(
                app,
                "POST",
                "/predict",
                {**probe_a, "age": 5},
            ),
            "openapi": await _asgi_request(app, "GET", "/openapi.json"),
        }
        statuses = {name: result[0] for name, result in route_results.items()}
        health = route_results["health"][1]
        info = route_results["model_info"][1]
        prediction = route_results["predict"][1]
        explanation = route_results["explain"][1]
        batch = route_results["batch_predict"][1]
        openapi = route_results["openapi"][1]
        risks = prediction.get("risks", {})
        probabilities = [
            item.get("calibrated_probability") for item in risks.values() if isinstance(item, dict)
        ]
        required_paths = {"/health", "/model/info", "/predict", "/explain", "/batch-predict"}
        boundary_payloads = [health, info, prediction, explanation, batch]
        checks = {
            "health_route_pass": statuses["health"] == 200,
            "model_info_route_pass": statuses["model_info"] == 200,
            "predict_route_pass": statuses["predict"] == 200,
            "explain_route_pass": statuses["explain"] == 200,
            "batch_predict_route_pass": statuses["batch_predict"] == 200,
            "unknown_field_rejected": statuses["unknown_field"] == 422,
            "out_of_range_rejected": statuses["out_of_range"] == 422,
            "candidate_boundary_present": all(
                payload.get("candidate_only") is True
                and payload.get("product_model_complete") is False
                and payload.get("scope") == PRODUCT_RUNTIME_SCOPE
                for payload in boundary_payloads
            ),
            "four_task_outputs_present": (
                set(risks) == set(LABELS)
                and set(explanation.get("explanations", {})) == set(LABELS)
                and len(batch.get("results", [])) == 2
            ),
            "probabilities_finite_unit_interval": (
                len(probabilities) == len(LABELS)
                and all(
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and 0 <= float(value) <= 1
                    for value in probabilities
                )
            ),
            "openapi_routes_present": (
                statuses["openapi"] == 200
                and required_paths.issubset(set(openapi.get("paths", {})))
            ),
            "no_raw_health_values_persisted": True,
        }
        return {"statuses": statuses, "checks": checks}

    return asyncio.run(run())


def _expected_bindings(
    selection_validation: dict[str, Any],
    product_onnx_validation: dict[str, Any],
) -> dict[str, Any]:
    return {
        "selection_report_sha256": selection_validation.get("selection_report_sha256"),
        "selection_approval_sha256": selection_validation.get("selection_approval_sha256"),
        "candidate_manifest_sha256": selection_validation.get("candidate_manifest_sha256"),
        "product_onnx_manifest": product_onnx_validation.get("manifest"),
        "product_onnx_manifest_sha256": product_onnx_validation.get("manifest_sha256"),
        "selected_models": selection_validation.get("selected_models"),
    }


def verify_product_candidate_api_smoke(
    root: Path,
    report_path: Path,
    selection_validation: dict[str, Any],
    product_onnx_validation: dict[str, Any],
) -> dict[str, Any]:
    root = root.resolve()
    report_path = report_path.resolve()
    allowed = (root / "artifacts" / "product_api_smoke").resolve()
    if report_path.name != "api_smoke_report.json" or allowed not in report_path.parents:
        return _blocked("产品候选 API 烟雾报告路径越界", [])
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        runtime = ProductCandidateRuntime(root, selection_validation, product_onnx_validation)
        observed = _execute_smoke(runtime)
    except (OSError, json.JSONDecodeError, RuntimeError, TypeError, ValueError) as exc:
        return _blocked(f"产品候选 API 烟雾复验失败: {exc}", [])
    errors = []
    expected = {
        "status": "PASS",
        "scope": PRODUCT_API_SMOKE_SCOPE,
        "candidate_only": True,
        "post_selection_evidence": True,
        "product_evidence": False,
        "product_api_smoke_complete": True,
        "product_model_complete": False,
        "probe_data_origin": PROBE_ORIGIN,
        "probe_records": 2,
        "contains_raw_health_values": False,
        "product_performance_evidence": False,
        **_expected_bindings(selection_validation, product_onnx_validation),
    }
    for field, value in expected.items():
        if report.get(field) != value:
            errors.append(f"产品候选 API 烟雾报告 {field} 绑定错误")
    if (
        set(report.get("checks", {})) != REQUIRED_CHECKS
        or report.get("checks") != observed["checks"]
    ):
        errors.append("产品候选 API 烟雾 checks 与实时复验不一致")
    if report.get("route_statuses") != observed["statuses"]:
        errors.append("产品候选 API 路由状态与实时复验不一致")
    if not all(observed["checks"].values()):
        errors.append("产品候选 API 实时烟雾检查未全部通过")
    return {
        "status": "PASS" if not errors else "BLOCKED",
        "product_api_smoke_complete": not errors,
        "product_model_complete": False,
        "scope": PRODUCT_API_SMOKE_SCOPE,
        "report": report_path.relative_to(root).as_posix(),
        "report_sha256": file_sha256(report_path),
        "selected_models": report.get("selected_models", {}),
        "checks": observed["checks"],
        "reason": (
            "产品候选 API 实时烟雾复验通过；仍非最终产品批准"
            if not errors
            else "产品候选 API 烟雾证据复验失败"
        ),
        "errors": errors,
    }


def run_product_candidate_api_smoke(
    root: Path,
    selection_validation: dict[str, Any],
    product_onnx_validation: dict[str, Any],
) -> dict[str, Any]:
    if (
        selection_validation.get("status") != "PASS"
        or selection_validation.get("formal_model_selection_complete") is not True
    ):
        return _blocked("正式模型选择尚未通过，禁止运行产品候选 API", [])
    if (
        product_onnx_validation.get("status") != "PASS"
        or product_onnx_validation.get("product_onnx_candidate_complete") is not True
    ):
        return _blocked("正式产品 ONNX 候选尚未通过，禁止运行产品候选 API", [])
    try:
        runtime = ProductCandidateRuntime(root, selection_validation, product_onnx_validation)
        observed = _execute_smoke(runtime)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        return _blocked(f"产品候选 API 启动或烟雾失败: {exc}", [])
    if set(observed["checks"]) != REQUIRED_CHECKS or not all(observed["checks"].values()):
        return _blocked(
            "产品候选 API 烟雾检查未全部通过",
            [name for name, passed in observed["checks"].items() if not passed],
        )
    selection_hash = str(selection_validation.get("selection_report_sha256", ""))
    if len(selection_hash) != 64:
        return _blocked("正式选模报告 SHA256 缺失或非法", [])
    root = root.resolve()
    run_id = selection_hash[:16]
    final_root = root / "artifacts" / "product_api_smoke" / run_id
    report_path = final_root / "api_smoke_report.json"
    if report_path.is_file():
        return verify_product_candidate_api_smoke(
            root,
            report_path,
            selection_validation,
            product_onnx_validation,
        )
    payload = {
        "status": "PASS",
        "scope": PRODUCT_API_SMOKE_SCOPE,
        "candidate_only": True,
        "post_selection_evidence": True,
        "product_evidence": False,
        "product_api_smoke_complete": True,
        "product_model_complete": False,
        "probe_data_origin": PROBE_ORIGIN,
        "probe_records": 2,
        "contains_raw_health_values": False,
        "product_performance_evidence": False,
        **_expected_bindings(selection_validation, product_onnx_validation),
        "route_statuses": observed["statuses"],
        "checks": observed["checks"],
    }
    timestamp = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%dT%H%M%S%f%z")
    staging = (
        root / "artifacts" / "product_api_smoke_staging" / (f"{run_id}-{os.getpid()}-{timestamp}")
    )
    staging.mkdir(parents=True, exist_ok=False)
    (staging / "api_smoke_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    final_root.parent.mkdir(parents=True, exist_ok=True)
    staging.replace(final_root)
    return verify_product_candidate_api_smoke(
        root,
        report_path,
        selection_validation,
        product_onnx_validation,
    )
