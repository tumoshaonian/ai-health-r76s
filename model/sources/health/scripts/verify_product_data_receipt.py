from __future__ import annotations

import json
from pathlib import Path

from health_model.product_data_receipt import (
    EVIDENCE_REGISTRY_PATH,
    RECEIPT_PATH,
    verify_product_data_receipt,
)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs" / "compliance" / "data_rights_evidence" / "product_data_manifest.json"


def main() -> int:
    result = verify_product_data_receipt(
        ROOT,
        MANIFEST,
        ROOT / EVIDENCE_REGISTRY_PATH,
        ROOT / RECEIPT_PATH,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
