from __future__ import annotations

import json
from pathlib import Path

from health_model.rk3568_validation import RK3568_REPORT, verify_rk3568_validation

ROOT = Path(__file__).resolve().parents[1]
POST_SELECTION = ROOT / "reports" / "post_selection_validation.json"
OUTPUT_JSON = ROOT / "reports" / "rk3568_validation_gate.json"
OUTPUT_MD = ROOT / "reports" / "rk3568_validation_gate.md"


def _blocked(reason: str) -> dict:
    return {
        "status": "BLOCKED",
        "hardware_validation_complete": False,
        "product_model_complete": False,
        "reason": reason,
        "errors": [reason],
    }


def main() -> int:
    try:
        post = json.loads(POST_SELECTION.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        result = _blocked(f"上线前验证结果不可用: {exc}")
    else:
        manifest_relative = post.get("product_onnx_manifest")
        if (
            post.get("status") != "PASS"
            or post.get("post_selection_validation_complete") is not True
            or not isinstance(manifest_relative, str)
        ):
            result = _blocked("正式上线前验证尚未通过")
        else:
            manifest_path = (ROOT / manifest_relative).resolve()
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                result = _blocked(f"产品 ONNX manifest 不可用: {exc}")
            else:
                result = verify_rk3568_validation(
                    ROOT,
                    ROOT / RK3568_REPORT,
                    expected_scope="商业授权中国目标人群正式上线模型",
                    onnx_manifest_path=manifest_path,
                    onnx_manifest=manifest,
                    selected_models=post.get("selected_models", {}),
                )
                result["reason"] = (
                    "RK3568 四任务实机证据、阈值和模型绑定通过"
                    if result["status"] == "PASS"
                    else "RK3568 实机证据未通过"
                )

    OUTPUT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    OUTPUT_MD.write_text(
        "# RK3568 正式实机验证门禁\n\n"
        f"- 状态：{result['status']}\n"
        f"- 实机验证完成：{'是' if result['hardware_validation_complete'] else '否'}\n"
        "- 产品模型完成：否\n"
        f"- 原因：{result['reason']}\n\n"
        "无真实 RK3568、正式 RKNN 和具名批准时必须保持 BLOCKED。\n",
        encoding="utf-8",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
