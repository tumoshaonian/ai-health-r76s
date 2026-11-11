from __future__ import annotations

import argparse
import json
from pathlib import Path

import uvicorn
from verify_product_data_gate import DATA_MANIFEST, verify

from health_model.model_selection import validate_formal_model_selection
from health_model.product_candidate import validate_product_candidate
from health_model.product_candidate_runtime import (
    ProductCandidateRuntime,
    create_product_candidate_app,
)
from health_model.product_onnx import export_selected_product_onnx

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="启动正式产品候选 ONNX API；门禁未通过时禁止监听端口。"
    )
    parser.add_argument("--candidate-manifest")
    parser.add_argument(
        "--selection-report",
        default="reports/formal_model_selection_report.json",
    )
    parser.add_argument(
        "--selection-approval",
        default="docs/compliance/model_selection_approval.json",
    )
    parser.add_argument("--port", type=int, default=8010)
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
    if selection.get("status") != "PASS" or product_onnx.get("status") != "PASS":
        result = {
            "status": "BLOCKED",
            "product_candidate_api_started": False,
            "product_model_complete": False,
            "reason": "正式选模或产品 ONNX 候选尚未通过，未监听端口",
            "errors": list(
                dict.fromkeys(
                    [
                        *selection.get("errors", []),
                        *product_onnx.get("errors", []),
                    ]
                )
            ),
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    try:
        runtime = ProductCandidateRuntime(ROOT, selection, product_onnx)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "product_candidate_api_started": False,
                    "product_model_complete": False,
                    "reason": f"产品候选运行时复验失败: {exc}",
                    "errors": [],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2
    app = create_product_candidate_app(runtime)
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        reload=False,
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
