from __future__ import annotations

import json
from pathlib import Path

from verify_product_data_gate import verify_pre_sample_size

from health_model.product_sample_size import (
    SAMPLE_SIZE_REPORT,
    analyze_registered_product_data,
    render_markdown,
)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs" / "compliance" / "data_rights_evidence" / "product_data_manifest.json"
REPORT_JSON = ROOT / SAMPLE_SIZE_REPORT
REPORT_MD = ROOT / "reports" / "sample_size_analysis.md"


def main() -> int:
    pre_gate = verify_pre_sample_size()
    if pre_gate.get("status") != "PASS":
        result = {
            "schema_version": "1.0.0",
            "scope": "商业授权中国目标人群正式产品数据 / 样本量与复杂度分析",
            "status": "BLOCKED",
            "analysis_complete": False,
            "product_training_allowed": False,
            "contains_raw_values": False,
            "errors": [
                "产品数据预门禁未通过，禁止读取数据生成样本量分析",
                *pre_gate["errors"],
            ],
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    analysis = analyze_registered_product_data(ROOT, MANIFEST)
    if analysis.get("status") != "ANALYSIS_COMPLETE_REQUIRES_APPROVAL":
        print(json.dumps(analysis, ensure_ascii=False, indent=2))
        return 2
    REPORT_JSON.write_text(
        json.dumps(analysis, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    REPORT_MD.write_text(render_markdown(analysis), encoding="utf-8")
    print(json.dumps(analysis, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
