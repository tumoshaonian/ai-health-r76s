from __future__ import annotations

import json
from pathlib import Path

from verify_product_data_gate import DATA_MANIFEST, verify

from health_model.product_candidate import validate_product_candidate
from health_model.product_training import (
    PRODUCT_CANDIDATE_SCOPE,
    train_product_simple_baseline,
)

ROOT = Path(__file__).resolve().parents[1]
ATTEMPT_JSON = ROOT / "reports" / "product_training_attempt.json"
ATTEMPT_MD = ROOT / "reports" / "product_training_attempt.md"
REPORT_JSON = ROOT / "reports" / "product_simple_baseline_latest.json"
REPORT_MD = ROOT / "reports" / "product_simple_baseline_latest.md"


def write_attempt(result: dict) -> None:
    ATTEMPT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    ATTEMPT_MD.write_text(
        "\n".join(
            [
                "# Phase B 正式简单基线训练尝试",
                "",
                f"- 状态：{result['status']}",
                f"- 正式训练已启动：{'是' if result['training_started'] else '否'}",
                "- 产品模型已完成：否",
                f"- 原因：{result['reason']}",
                "",
                "门禁通过前不会创建任何 product candidate checkpoint。",
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def write_completed_report(result: dict) -> None:
    REPORT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        f"# {PRODUCT_CANDIDATE_SCOPE}",
        "",
        "- 仅完成正式数据上的简单 Logistic 基线候选。",
        f"- 候选完整性与数据门禁复验：{result['candidate_verification']['status']}。",
        "- 尚未完成正式模型选择、医学复核、ONNX、产品验收或上线批准。",
        "",
        "| 任务 | Train N | Validation N | Development Test N | 独立验证分区 |",
        "|---|---:|---:|---:|---|",
    ]
    for task, item in result["tasks"].items():
        independent = ", ".join(
            f"{name}={value['metrics']['n']}"
            for name, value in item["independent_validation"].items()
        )
        lines.append(
            f"| {task} | {item['train_n']} | {item['validation_n']} | "
            f"{item['development_test']['metrics']['n']} | "
            f"{independent} |"
        )
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    gate = verify()
    result = train_product_simple_baseline(ROOT, DATA_MANIFEST, gate)
    if result["status"] == "BLOCKED":
        write_attempt(result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    first_checkpoint = ROOT / next(iter(result["tasks"].values()))["checkpoint"]
    verification = validate_product_candidate(
        ROOT,
        DATA_MANIFEST,
        first_checkpoint.parent / "run_manifest.json",
        verify(),
    )
    result["candidate_verification"] = verification
    write_completed_report(result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if verification["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
