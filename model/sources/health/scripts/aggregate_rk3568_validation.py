from __future__ import annotations

import argparse
import hashlib
import json
import os
import uuid
from pathlib import Path

from health_model.nhanes import LABELS
from health_model.rk3568_validation import (
    RK3568_APPROVAL,
    RK3568_REPORT,
    RK3568_SCHEMA_VERSION,
    verify_rk3568_validation,
)

ROOT = Path(__file__).resolve().parents[1]
SCOPE = "商业授权中国目标人群正式上线模型"
POST_SELECTION = ROOT / "reports" / "post_selection_validation.json"
REPORT = ROOT / RK3568_REPORT
EVIDENCE_ROOT = (ROOT / "reports" / "rk3568_device").resolve()
METRICS = [
    "test_samples",
    "raw_max_abs_error",
    "calibrated_max_abs_error",
    "p95_latency_ms",
    "peak_memory_mb",
    "max_temperature_c",
    "soak_minutes",
    "inference_failures",
    "missingness_scenarios",
]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _blocked(reason: str, errors: list[str] | None = None) -> dict:
    return {
        "status": "BLOCKED",
        "hardware_validation_complete": False,
        "product_model_complete": False,
        "reason": reason,
        "errors": errors or [reason],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="原子汇总四任务真实 RK3568 实机报告。")
    parser.add_argument("--evidence-dir", required=True)
    args = parser.parse_args()
    evidence_dir = Path(args.evidence_dir).resolve()
    markers = evidence_dir.as_posix().casefold()
    if EVIDENCE_ROOT not in evidence_dir.parents or any(
        marker in markers for marker in ["synthetic", "nhanes", "engineering"]
    ):
        result = _blocked("实机证据目录越界或属于工程/Demo 范围")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2

    try:
        post = json.loads(POST_SELECTION.read_text(encoding="utf-8"))
        manifest_relative = post["product_onnx_manifest"]
        manifest_path = (ROOT / manifest_relative).resolve()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        result = _blocked(f"正式上线前验证或产品 ONNX 不可用: {exc}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    selected_models = post.get("selected_models", {})
    if (
        post.get("status") != "PASS"
        or post.get("post_selection_validation_complete") is not True
        or set(selected_models) != set(LABELS)
        or post.get("product_onnx_manifest_sha256") != _sha256(manifest_path)
    ):
        result = _blocked("正式上线前验证、模型集合或产品 ONNX hash 未通过")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2

    if REPORT.is_file():
        existing = verify_rk3568_validation(
            ROOT,
            REPORT,
            expected_scope=SCOPE,
            onnx_manifest_path=manifest_path,
            onnx_manifest=manifest,
            selected_models=selected_models,
        )
        existing["reason"] = (
            "既有 RK3568 汇总只读复验"
            if existing["status"] == "PASS"
            else "既有 RK3568 汇总无效，拒绝覆盖"
        )
        print(json.dumps(existing, ensure_ascii=False, indent=2))
        return 0 if existing["status"] == "PASS" else 2

    approval = ROOT / RK3568_APPROVAL
    if not approval.is_file():
        result = _blocked("缺少具名 RK3568 验收阈值批准")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    models = manifest.get("models", {})
    tasks = {}
    errors = []
    for task in LABELS:
        evidence = evidence_dir / f"{task}.json"
        if not evidence.is_file():
            errors.append(f"{task}: 实机报告缺失")
            continue
        try:
            measured = json.loads(evidence.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            errors.append(f"{task}: 实机报告不是合法 JSON")
            continue
        source = models.get(task, {})
        tasks[task] = {
            "task": task,
            "selected_model_id": selected_models[task],
            "onnx_file": source.get("onnx_file"),
            "onnx_sha256": source.get("onnx_sha256"),
            "rknn_file": measured.get("rknn_file"),
            "rknn_sha256": measured.get("rknn_sha256"),
            "conversion_manifest": measured.get("conversion_manifest"),
            "conversion_manifest_sha256": measured.get("conversion_manifest_sha256"),
            "device_evidence": evidence.relative_to(ROOT).as_posix(),
            "device_evidence_sha256": _sha256(evidence),
            **{field: measured.get(field) for field in METRICS},
        }
    if errors:
        result = _blocked("四任务 RK3568 实机报告不完整", errors)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2

    payload = {
        "schema_version": RK3568_SCHEMA_VERSION,
        "scope": SCOPE,
        "status": "PASS",
        "target_platform": "rk3568",
        "hardware_measured": True,
        "simulated": False,
        "candidate_only": True,
        "hardware_validation_complete": True,
        "product_model_complete": False,
        "selected_models": selected_models,
        "product_onnx_manifest": manifest_path.relative_to(ROOT).as_posix(),
        "product_onnx_manifest_sha256": _sha256(manifest_path),
        "approval": approval.relative_to(ROOT).as_posix(),
        "approval_sha256": _sha256(approval),
        "tasks": tasks,
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    temporary = REPORT.with_name(f".{REPORT.stem}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.link(temporary, REPORT)
    except FileExistsError:
        temporary.unlink()
        result = _blocked("提交时发现既有 RK3568 汇总，拒绝覆盖")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        result = _blocked(f"RK3568 汇总原子提交失败: {exc}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    else:
        temporary.unlink()
    verified = verify_rk3568_validation(
        ROOT,
        REPORT,
        expected_scope=SCOPE,
        onnx_manifest_path=manifest_path,
        onnx_manifest=manifest,
        selected_models=selected_models,
    )
    if verified["status"] != "PASS":
        REPORT.unlink()
        verified["reason"] = "实机汇总复验失败，未保留无效报告"
    else:
        verified["reason"] = "四任务真实 RK3568 实机证据原子汇总并复验通过"
    print(json.dumps(verified, ensure_ascii=False, indent=2))
    return 0 if verified["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
