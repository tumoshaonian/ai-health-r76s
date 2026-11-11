from __future__ import annotations

import argparse
import json
from pathlib import Path

from verify_product_data_gate import DATA_MANIFEST, verify

from health_model.model_selection import validate_formal_model_selection
from health_model.product_candidate import validate_product_candidate

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_JSON = ROOT / "reports" / "formal_model_selection_validation.json"
OUTPUT_MD = ROOT / "reports" / "formal_model_selection_validation.md"


def write_output(result: dict) -> None:
    OUTPUT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# Phase B 正式模型选择验证",
        "",
        f"- 状态：{result['status']}",
        "- 正式模型选择完成：" + ("是" if result["formal_model_selection_complete"] else "否"),
        "- 产品模型完成：否",
        f"- 原因：{result['reason']}",
        "",
        "选模 PASS 仍不是产品最终验收；后续验证、解释、ONNX、API、隐私安全和医学审查不得跳过。",
        "",
        "## 错误",
        "",
    ]
    lines.extend(f"- {error}" for error in result.get("errors", []))
    OUTPUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="验证正式模型选择证据；不批准产品上线。")
    parser.add_argument("--candidate-manifest")
    parser.add_argument(
        "--selection-report",
        default="reports/formal_model_selection_report.json",
    )
    parser.add_argument(
        "--approval",
        default="docs/compliance/model_selection_approval.json",
    )
    args = parser.parse_args()
    candidate_path = ROOT / args.candidate_manifest if args.candidate_manifest else None
    candidate = validate_product_candidate(ROOT, DATA_MANIFEST, candidate_path, verify())
    result = validate_formal_model_selection(
        ROOT,
        candidate,
        ROOT / args.selection_report,
        ROOT / args.approval,
    )
    write_output(result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
