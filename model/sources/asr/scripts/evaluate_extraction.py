"""Evaluate deterministic health extraction and confirmation storage semantics."""

from __future__ import annotations

import json
import runpy
import sys
import tempfile
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from extraction import extract
from storage import insert_record, query_records


TODAY = date(2026, 7, 16)
CHAT = ["今天天气不错", "帮我打开电视", "大家晚上好", "我有点累", "明天记得买菜"]


def main() -> int:
    namespace = runpy.run_path(str(ROOT / "tests" / "test_extraction.py"))
    cases = namespace["CASES"]
    details = []
    correct = 0
    for text, metric, value, secondary in cases:
        result = extract(text, today=TODAY)
        found = {item["metric"]: item for item in result["measurements"]}
        item = found.get(metric)
        passed = bool(
            item
            and abs(float(item["value"]) - float(value)) < 1e-6
            and item["value_secondary"] == secondary
        )
        correct += int(passed)
        details.append({"text": text, "expected_metric": metric, "passed": passed})

    false_positives = sum(bool(extract(text, today=TODAY)["measurements"]) for text in CHAT)
    with tempfile.TemporaryDirectory(prefix="health-extraction-") as temporary:
        database = Path(temporary) / "records.db"
        payload = extract("妈妈今天血压120/80，心率72", today=TODAY)
        before = query_records(database)
        inserted = insert_record(payload, database)
        after = query_records(database)
    accuracy = correct / len(cases)
    report = {
        "passed": accuracy >= 0.9 and false_positives == 0 and not before and len(inserted) == 2,
        "fixed_cases": len(cases),
        "correct_cases": correct,
        "accuracy": round(accuracy, 6),
        "chat_cases": len(CHAT),
        "chat_false_positives": false_positives,
        "confirmation_inserted_rows": len(inserted),
        "confirmation_queried_rows": len(after),
        "temporary_database_removed": True,
        "details": details,
    }
    json_path = ROOT / "reports" / "extraction_evaluation.json"
    md_path = ROOT / "reports" / "extraction_evaluation.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(
        "\n".join(
            [
                "# Health extraction evaluation",
                "",
                f"- Passed: `{report['passed']}`",
                f"- Fixed cases: `{correct}/{len(cases)}` (`{accuracy:.1%}`)",
                f"- Chat false positives: `{false_positives}/{len(CHAT)}`",
                f"- Confirmed SQLite rows: `{len(inserted)}`; queried rows: `{len(after)}`",
                "- The test database was temporary and has been removed.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
