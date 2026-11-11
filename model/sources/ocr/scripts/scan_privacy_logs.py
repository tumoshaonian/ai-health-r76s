from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from health_ocr.privacy import contains_health_value, detect_sensitive_categories

ROOT = Path(__file__).resolve().parents[1]
LOG_ROOT = ROOT / "logs"
REPORT = ROOT / "reports" / "privacy_log_scan.json"
TEXT_SUFFIXES = {".log", ".jsonl", ".txt"}


def scan_logs(log_root: Path, *, project_root: Path = ROOT) -> dict[str, object]:
    findings: list[dict[str, object]] = []
    scanned_files = 0
    for path in sorted(log_root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        scanned_files += 1
        text = path.read_text(encoding="utf-8", errors="replace")
        for line_number, line in enumerate(text.splitlines(), start=1):
            categories = detect_sensitive_categories(line)
            if contains_health_value(line):
                categories.append("health_value_pattern")
            if categories:
                try:
                    relative_path = path.relative_to(project_root).as_posix()
                except ValueError:
                    relative_path = path.relative_to(log_root).as_posix()
                findings.append(
                    {
                        "path": relative_path,
                        "line": line_number,
                        "categories": categories,
                    }
                )
    return {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "scope": "ordinary_project_logs_only",
        "scanned_files": scanned_files,
        "finding_count": len(findings),
        "findings": findings,
        "status": "PASS" if not findings else "FAIL",
        "note": "No log text is copied into this report.",
    }


def main() -> int:
    payload = scan_logs(LOG_ROOT)
    temporary = REPORT.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(REPORT)
    print(json.dumps({"status": payload["status"], "findings": payload["finding_count"]}))
    return 0 if payload["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
