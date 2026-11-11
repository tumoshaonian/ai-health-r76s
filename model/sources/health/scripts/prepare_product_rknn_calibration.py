from __future__ import annotations

import json
from pathlib import Path

from verify_product_data_gate import DATA_MANIFEST, verify

from health_model.model_selection import validate_formal_model_selection
from health_model.product_candidate import validate_product_candidate
from health_model.product_onnx import export_selected_product_onnx
from health_model.product_rknn_calibration import prepare_product_rknn_calibration

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_JSON = ROOT / "reports" / "product_rknn_calibration_gate.json"
OUTPUT_MD = ROOT / "reports" / "product_rknn_calibration_gate.md"


def main() -> int:
    gate = verify()
    candidate = validate_product_candidate(ROOT, DATA_MANIFEST, None, gate)
    selection = validate_formal_model_selection(
        ROOT,
        candidate,
        ROOT / "reports" / "formal_model_selection_report.json",
        ROOT / "docs" / "compliance" / "model_selection_approval.json",
    )
    product_onnx = export_selected_product_onnx(ROOT, DATA_MANIFEST, selection)
    result = prepare_product_rknn_calibration(
        ROOT,
        DATA_MANIFEST,
        gate,
        selection,
        product_onnx,
    )
    OUTPUT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    OUTPUT_MD.write_text(
        "# 正式产品 RKNN 校准集门禁\n\n"
        f"- 状态：{result['status']}\n"
        f"- 校准集完成：{'是' if result['product_rknn_calibration_complete'] else '否'}\n"
        "- 产品模型完成：否\n"
        f"- 原因：{result['reason']}\n\n"
        "只有商业授权正式数据、选模和产品 ONNX 全部通过后才写入隔离 artifacts。\n",
        encoding="utf-8",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
