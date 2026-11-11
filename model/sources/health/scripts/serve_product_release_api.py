from __future__ import annotations

import argparse
import json
from pathlib import Path

import uvicorn
from verify_delivery import check_product_acceptance, check_product_gate

from health_model.product_release_runtime import (
    ProductReleaseRuntime,
    create_product_release_app,
)

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="启动已通过最终验收的产品 release API；未发布时禁止监听。"
    )
    parser.add_argument("--port", type=int, default=8011)
    args = parser.parse_args()
    acceptance = check_product_acceptance(check_product_gate())
    if acceptance.get("status") != "PASS":
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "product_release_api_started": False,
                    "product_model_complete": False,
                    "reason": "最终产品验收尚未通过，未监听端口",
                    "errors": acceptance.get("errors", []),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2
    release_id = str(acceptance["acceptance_report_sha256"])[:16]
    release_manifest = ROOT / "deploy" / "product_releases" / release_id / "release_manifest.json"
    try:
        runtime = ProductReleaseRuntime(ROOT, release_manifest, acceptance)
    except (OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "product_release_api_started": False,
                    "product_model_complete": False,
                    "reason": f"产品 release 运行时复验失败: {exc}",
                    "errors": [],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2
    uvicorn.run(
        create_product_release_app(runtime),
        host="127.0.0.1",
        port=args.port,
        reload=False,
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
