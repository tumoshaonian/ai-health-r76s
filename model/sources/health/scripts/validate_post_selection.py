from __future__ import annotations

import argparse
import json
from pathlib import Path

from verify_product_data_gate import DATA_MANIFEST, verify

from health_model.model_selection import validate_formal_model_selection
from health_model.post_selection_validation import validate_post_selection_evidence
from health_model.product_api_smoke import run_product_candidate_api_smoke
from health_model.product_candidate import validate_product_candidate
from health_model.product_onnx import export_selected_product_onnx

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_JSON = ROOT / "reports" / "post_selection_validation.json"
OUTPUT_MD = ROOT / "reports" / "post_selection_validation.md"


def write_output(result: dict) -> None:
    OUTPUT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# Phase B 正式模型上线前验证门禁",
        "",
        f"- 状态：{result['status']}",
        "- 上线前验证完成：" + ("是" if result["post_selection_validation_complete"] else "否"),
        "- 产品模型完成：否",
        f"- 原因：{result['reason']}",
        "",
        "该门禁通过仍不是最终上线批准；真实硬件、最终责任签署和完整产品证据不得跳过。",
        "",
        "## 错误",
        "",
    ]
    lines.extend(f"- {error}" for error in result.get("errors", []))
    OUTPUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="验证正式选模后的独立验证与部署证据。")
    parser.add_argument("--candidate-manifest")
    parser.add_argument(
        "--selection-report",
        default="reports/formal_model_selection_report.json",
    )
    parser.add_argument(
        "--selection-approval",
        default="docs/compliance/model_selection_approval.json",
    )
    parser.add_argument(
        "--validation-report",
        default="reports/post_selection_evidence_report.json",
    )
    parser.add_argument(
        "--validation-approval",
        default="docs/compliance/post_selection_validation_approval.json",
    )
    args = parser.parse_args()
    candidate_path = ROOT / args.candidate_manifest if args.candidate_manifest else None
    candidate = validate_product_candidate(ROOT, DATA_MANIFEST, candidate_path, verify())
    selection = validate_formal_model_selection(
        ROOT,
        candidate,
        ROOT / args.selection_report,
        ROOT / args.selection_approval,
    )
    product_onnx = export_selected_product_onnx(ROOT, DATA_MANIFEST, selection)
    api_smoke = run_product_candidate_api_smoke(ROOT, selection, product_onnx)
    result = validate_post_selection_evidence(
        ROOT,
        selection,
        product_onnx,
        api_smoke,
        ROOT / args.validation_report,
        ROOT / args.validation_approval,
    )
    write_output(result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
