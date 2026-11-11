from __future__ import annotations

import json
from pathlib import Path

from verify_delivery import check_product_acceptance, check_product_gate

from health_model.product_release_runtime import run_product_release_api_smoke

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_JSON = ROOT / "reports" / "product_release_api_smoke.json"
OUTPUT_MD = ROOT / "reports" / "product_release_api_smoke.md"


def main() -> int:
    acceptance = check_product_acceptance(check_product_gate())
    acceptance_sha = str(acceptance.get("acceptance_report_sha256", ""))
    release_manifest = (
        ROOT / "deploy" / "product_releases" / acceptance_sha[:16] / "release_manifest.json"
    )
    result = run_product_release_api_smoke(ROOT, release_manifest, acceptance)
    OUTPUT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# 正式产品 release API 烟雾",
        "",
        f"- 状态：{result['status']}",
        "- API 烟雾完成：" + ("是" if result["product_release_api_smoke_complete"] else "否"),
        "- 产品模型完成：" + ("是" if result["product_model_complete"] else "否"),
        f"- 原因：{result['reason']}",
        "",
        "固定探针仅验证发布后路由与 schema，不保存原始健康数值，也不产生新的性能指标。",
        "",
        "## 错误",
        "",
    ]
    lines.extend(f"- {error}" for error in result.get("errors", []))
    OUTPUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
