from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = ROOT / "state" / "tooling_inventory.json"
REPORT = ROOT / "reports" / "tooling_audit.md"


def main() -> int:
    errors: list[str] = []
    try:
        inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        inventory = {}
        errors.append(f"inventory_unreadable:{type(exc).__name__}")
    if inventory.get("secrets_recorded") is not False:
        errors.append("inventory_must_explicitly_record_no_secrets")
    if not REPORT.is_file():
        errors.append("tooling_audit_report_missing")
    capabilities = inventory.get("capabilities")
    if not isinstance(capabilities, list) or not capabilities:
        errors.append("capability_inventory_missing")
    status = "PASS" if not errors else "BLOCKED"
    print(json.dumps({"status": status, "errors": errors}, ensure_ascii=False))
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(main())

