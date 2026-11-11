from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from health_model.synthetic_demo import DEMO_DISCLAIMER, DEMO_SCOPE, POPULATION_PROFILE

ROOT = Path(__file__).resolve().parents[1]
REPORT_JSON = ROOT / "reports" / "synthetic_demo_loop_latest.json"
REPORT_MD = ROOT / "reports" / "synthetic_demo_loop_latest.md"
PYTHON = sys.executable


def run_stage(
    name: str,
    arguments: list[str],
    expected_exit_codes: set[int],
    expected_json_status: str | None = None,
    stdin: str | None = None,
) -> dict:
    process = subprocess.run(
        arguments,
        cwd=ROOT,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )
    parsed_status = None
    if expected_json_status is not None:
        try:
            parsed_status = json.loads(process.stdout).get("status")
        except json.JSONDecodeError:
            parsed_status = "INVALID_JSON"
    passed = process.returncode in expected_exit_codes and (
        expected_json_status is None or parsed_status == expected_json_status
    )
    return {
        "name": name,
        "status": "PASS" if passed else "FAIL",
        "exit_code": process.returncode,
        "expected_exit_codes": sorted(expected_exit_codes),
        "json_status": parsed_status,
        "expected_json_status": expected_json_status,
        "error_tail": ((process.stderr or process.stdout)[-2000:] if not passed else ""),
    }


def write_report(stages: list[dict]) -> dict:
    all_passed = all(stage["status"] == "PASS" for stage in stages)
    payload = {
        "loop": "synthetic_demo_safe_loop",
        "run_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
        "status": "PASS_SAFE_DEMO_LOOP" if all_passed else "FAIL",
        "scope": DEMO_SCOPE,
        "population_profile": POPULATION_PROFILE,
        "formal_product_training_started": False,
        "product_model_complete": False,
        "product_gate_expected_state": "BLOCKED",
        "stages": stages,
        "disclaimer": DEMO_DISCLAIMER,
    }
    REPORT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# 合成 Demo 安全 Loop：最新一轮",
        "",
        f"- 执行时间：{payload['run_at']}",
        f"- 状态：{payload['status']}",
        f"- scope：`{DEMO_SCOPE}`",
        "- 正式产品训练已启动：否",
        "- 产品模型已完成：否",
        "- 产品门禁预期状态：BLOCKED",
        "",
        "| 阶段 | 结果 | 退出码 | 预期退出码 |",
        "|---|---|---:|---|",
    ]
    for stage in stages:
        expected = ", ".join(str(code) for code in stage["expected_exit_codes"])
        lines.append(f"| {stage['name']} | {stage['status']} | {stage['exit_code']} | {expected} |")
    lines.extend(
        [
            "",
            "退出码 2 在产品就绪和产品最终验收阶段表示门禁按设计阻止正式训练/上线。",
            "若这两个阶段意外返回 0，本轮反而判为失败，避免合成数据被误当成正式产品数据。",
            "",
            DEMO_DISCLAIMER,
        ]
    )
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return payload


def main() -> int:
    test_run_id = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%dT%H%M%S%f%z")
    test_basetemp = f".test-tmp-loop/{test_run_id}-{os.getpid()}"
    stages = [
        run_stage(
            "generate_synthetic_demo",
            [PYTHON, "scripts/generate_synthetic_demo.py"],
            {0},
        ),
        run_stage(
            "train_synthetic_demo",
            [PYTHON, "scripts/train_synthetic_demo.py"],
            {0},
        ),
        run_stage(
            "verify_synthetic_demo",
            [PYTHON, "scripts/verify_synthetic_demo.py"],
            {0},
            expected_json_status="PASS",
        ),
        run_stage("ruff", [PYTHON, "-m", "ruff", "check", "."], {0}),
        run_stage(
            "pytest",
            [
                PYTHON,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                f"--basetemp={test_basetemp}",
            ],
            {0},
        ),
        run_stage(
            "demo_predict_smoke",
            [PYTHON, "scripts/demo_predict_cli.py"],
            {0},
            stdin='{"age":50,"gender":1,"bmi":24}',
        ),
        run_stage(
            "engineering_delivery",
            [PYTHON, "scripts/verify_delivery.py", "--engineering-only"],
            {0},
        ),
        run_stage(
            "product_data_receipt_fail_closed",
            [PYTHON, "scripts/verify_product_data_receipt.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "product_sample_size_fail_closed",
            [PYTHON, "scripts/analyze_product_sample_size.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "product_readiness_fail_closed",
            [PYTHON, "scripts/check_product_phase_readiness.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "formal_product_training_fail_closed",
            [PYTHON, "scripts/train_product_simple_baseline.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "product_candidate_integrity_fail_closed",
            [PYTHON, "scripts/validate_product_candidate.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "formal_p1_xgboost_training_fail_closed",
            [PYTHON, "scripts/train_product_p1_xgboost.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "formal_p2_mlp_training_fail_closed",
            [PYTHON, "scripts/train_product_p2_mlp.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "formal_model_selection_fail_closed",
            [PYTHON, "scripts/validate_formal_model_selection.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "product_onnx_export_fail_closed",
            [PYTHON, "scripts/export_product_onnx.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "product_rknn_calibration_fail_closed",
            [PYTHON, "scripts/prepare_product_rknn_calibration.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "product_candidate_api_smoke_fail_closed",
            [PYTHON, "scripts/verify_product_candidate_api.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "post_selection_validation_fail_closed",
            [PYTHON, "scripts/validate_post_selection.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "rk3568_validation_fail_closed",
            [PYTHON, "scripts/verify_rk3568_validation.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "product_final_fail_closed",
            [PYTHON, "scripts/verify_delivery.py"],
            {2},
        ),
        run_stage(
            "product_release_promotion_fail_closed",
            [PYTHON, "scripts/promote_product_release.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
        run_stage(
            "product_release_api_smoke_fail_closed",
            [PYTHON, "scripts/verify_product_release_api.py"],
            {2},
            expected_json_status="BLOCKED",
        ),
    ]
    payload = write_report(stages)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["status"] == "PASS_SAFE_DEMO_LOOP" else 1


if __name__ == "__main__":
    raise SystemExit(main())
