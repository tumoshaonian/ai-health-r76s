from __future__ import annotations

import json
from pathlib import Path

from verify_delivery import PRODUCT_ACCEPTANCE, check_product_acceptance, check_product_gate

from health_model.product_release import promote_product_release

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_JSON = ROOT / "reports" / "product_release_promotion.json"
OUTPUT_MD = ROOT / "reports" / "product_release_promotion.md"


def main() -> int:
    acceptance = check_product_acceptance(check_product_gate())
    try:
        result = promote_product_release(ROOT, acceptance, PRODUCT_ACCEPTANCE)
    except Exception as exc:  # noqa: BLE001 - persist an unexpected release failure truthfully
        result = {
            "status": "FAILED",
            "product_release_complete": False,
            "product_model_complete": False,
            "reason": "产品发布提升异常中止；不得使用不完整暂存目录",
            "errors": [f"{type(exc).__name__}: {exc}"],
        }
    OUTPUT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# 正式产品发布提升",
        "",
        f"- 状态：{result['status']}",
        "- 产品发布包完成：" + ("是" if result["product_release_complete"] else "否"),
        "- 产品模型完成：" + ("是" if result["product_model_complete"] else "否"),
        f"- 原因：{result['reason']}",
        "",
        "只有最终验收真实 PASS 后，才能把字节不变的正式 ONNX 候选原子提交为产品发布包。",
        "",
        "## 错误",
        "",
    ]
    lines.extend(f"- {error}" for error in result.get("errors", []))
    OUTPUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] == "PASS":
        return 0
    return 3 if result["status"] == "FAILED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
