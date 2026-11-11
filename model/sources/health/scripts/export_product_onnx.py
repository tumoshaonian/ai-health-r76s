from __future__ import annotations

import argparse
import json
from pathlib import Path

from verify_product_data_gate import DATA_MANIFEST, verify

from health_model.model_selection import validate_formal_model_selection
from health_model.product_candidate import validate_product_candidate
from health_model.product_onnx import export_selected_product_onnx

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_JSON = ROOT / "reports" / "product_onnx_export.json"
OUTPUT_MD = ROOT / "reports" / "product_onnx_export.md"


def write_output(result: dict) -> None:
    OUTPUT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# 正式选定模型 ONNX 导出",
        "",
        f"- 状态：{result['status']}",
        "- 产品 ONNX 候选完成：" + ("是" if result["product_onnx_candidate_complete"] else "否"),
        "- 产品模型完成：否",
        f"- 原因：{result['reason']}",
        "",
        "该入口只生成经正式 Test 数值对齐的部署候选，不能替代上线前验证、RK3568实机和最终批准。",
        "",
        "## 错误",
        "",
    ]
    lines.extend(f"- {error}" for error in result.get("errors", []))
    OUTPUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="导出已通过正式选模的产品 ONNX 候选。")
    parser.add_argument("--candidate-manifest")
    parser.add_argument(
        "--selection-report",
        default="reports/formal_model_selection_report.json",
    )
    parser.add_argument(
        "--selection-approval",
        default="docs/compliance/model_selection_approval.json",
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
    result = export_selected_product_onnx(ROOT, DATA_MANIFEST, selection)
    write_output(result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
