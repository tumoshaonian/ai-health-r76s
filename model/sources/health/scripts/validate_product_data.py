from __future__ import annotations

import json
from pathlib import Path

from health_model.product_data import validate_registered_product_data

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs" / "compliance" / "data_rights_evidence" / "product_data_manifest.json"
REPORT_JSON = ROOT / "reports" / "product_data_intake_validation.json"
REPORT_MD = ROOT / "reports" / "product_data_intake_validation.md"


def main() -> int:
    result = validate_registered_product_data(ROOT, MANIFEST)
    REPORT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# 正式产品数据机器接入验证",
        "",
        f"- 状态：{result['status']}",
        f"- 数据合同版本：{result.get('contract_version', 'N/A')}",
        "- 报告不保存原始健康数值或人物标识。",
        "",
        "## 错误",
        "",
    ]
    lines.extend(f"- {error}" for error in result["errors"])
    lines.extend(["", "## 数据集统计", ""])
    for item in result["datasets"]:
        lines.append(
            f"- `{item['dataset']}`：role={item['role']}，"
            f"rows={item['rows']}，persons={item['persons']}，"
            f"splits={item['splits']}"
        )
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
