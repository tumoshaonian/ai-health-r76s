from __future__ import annotations

import argparse
import json
from pathlib import Path

from verify_product_data_gate import DATA_MANIFEST, verify

from health_model.product_candidate import validate_product_candidate

ROOT = Path(__file__).resolve().parents[1]
REPORT_JSON = ROOT / "reports" / "product_candidate_validation.json"
REPORT_MD = ROOT / "reports" / "product_candidate_validation.md"


def write_report(result: dict) -> None:
    REPORT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# Phase B 正式简单基线候选完整性复验",
        "",
        f"- 状态：{result['status']}",
        "- 产品模型已完成：否",
        "- 允许进入正式模型选择："
        + ("是" if result["candidate_ready_for_formal_selection"] else "否"),
        f"- 原因：{result['reason']}",
        "",
        "该复验通过也只代表候选文件、数据快照和 manifest 一致，不代表正式模型或上线验收完成。",
        "",
        "## 错误",
        "",
    ]
    lines.extend(f"- {error}" for error in result.get("errors", []))
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="复验正式简单基线候选；不创建或批准产品模型。")
    parser.add_argument(
        "--candidate-manifest",
        help="checkpoints/product_candidates 下某次运行的 run_manifest.json",
    )
    args = parser.parse_args()
    candidate_manifest = ROOT / args.candidate_manifest if args.candidate_manifest else None
    result = validate_product_candidate(ROOT, DATA_MANIFEST, candidate_manifest, verify())
    write_report(result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
