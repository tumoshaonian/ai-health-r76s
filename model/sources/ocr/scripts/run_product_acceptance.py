from __future__ import annotations

import json

from health_ocr.release_gates import final_acceptance_errors


def main() -> int:
    errors = final_acceptance_errors()
    if errors:
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "final_product_acceptance": "BLOCKED",
                    "product_complete": False,
                    "reasons": errors,
                }
            )
        )
        return 2
    raise RuntimeError("all automated gates passed but named final acceptance is not configured")


if __name__ == "__main__":
    raise SystemExit(main())
