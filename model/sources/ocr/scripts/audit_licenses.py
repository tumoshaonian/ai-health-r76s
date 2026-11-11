from __future__ import annotations

import importlib.metadata
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JSON_REPORT = ROOT / "reports" / "license_audit.json"
MD_REPORT = ROOT / "reports" / "license_audit.md"
BLOCKED_TOKENS = ("AGPL", "GPL-", "UNKNOWN", "NOASSERTION")
RELEASE_CRITICAL = {
    "paddlepaddle",
    "paddleocr",
    "opencv-contrib-python",
    "numpy",
    "onnx",
    "onnxruntime",
    "fastapi",
    "pydantic",
    "pypdf",
    "pypdfium2",
    "pillow",
    "reportlab",
}


def normalize_license(distribution: importlib.metadata.Distribution) -> str:
    metadata = distribution.metadata
    expression = metadata.get("License-Expression")
    if expression:
        return expression.strip()
    license_value = (metadata.get("License") or "").strip()
    if license_value and "\n" not in license_value and len(license_value) < 200:
        return license_value
    classifiers = metadata.get_all("Classifier") or []
    license_classifiers = [item.split(" :: ")[-1] for item in classifiers if "License ::" in item]
    return "; ".join(license_classifiers) if license_classifiers else "UNKNOWN"


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def main() -> int:
    packages: list[dict[str, object]] = []
    blockers: list[str] = []
    for distribution in sorted(
        importlib.metadata.distributions(), key=lambda item: item.metadata["Name"].lower()
    ):
        name = distribution.metadata["Name"]
        normalized_name = name.lower()
        license_name = normalize_license(distribution)
        critical = normalized_name in RELEASE_CRITICAL
        needs_review = any(token in license_name.upper() for token in BLOCKED_TOKENS)
        if critical and needs_review:
            blockers.append(f"{name}=={distribution.version}:{license_name}")
        packages.append(
            {
                "name": name,
                "version": distribution.version,
                "license": license_name,
                "release_critical": critical,
                "requires_manual_review": needs_review,
            }
        )

    payload = {
        "schema_version": "1.0.0",
        "scope": "installed_python_dependencies_preliminary_audit",
        "status": "PASS_PRELIMINARY" if not blockers else "BLOCKED",
        "legal_approval": False,
        "pretrained_model_license_complete": False,
        "font_license_complete": False,
        "frontend_license_complete": True,
        "packages": packages,
        "blockers": blockers,
        "notice": "Metadata audit is not legal advice and does not approve a product release.",
    }
    atomic_write(JSON_REPORT, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    lines = [
        "# Preliminary Dependency License Audit",
        "",
        f"Status: `{payload['status']}`",
        "",
        "This is an automated metadata audit, not legal approval. Model weights, fonts, "
        "PDFium bundled licenses, and final binary notices require separate review.",
        "",
        "## Release-critical packages",
        "",
        "| Package | Version | Metadata license | Manual review |",
        "|---|---:|---|---:|",
    ]
    for package in packages:
        if package["release_critical"]:
            license_name = str(package["license"]).replace("|", "/")
            lines.append(
                f"| {package['name']} | {package['version']} | {license_name} | "
                f"{package['requires_manual_review']} |"
            )
    lines.extend(["", "## Blockers", ""])
    no_blocker_message = "- No metadata blocker; legal approval still required."
    lines.extend([f"- {item}" for item in blockers] or [no_blocker_message])
    atomic_write(MD_REPORT, "\n".join(lines) + "\n")
    print(json.dumps({"status": payload["status"], "blockers": blockers}, ensure_ascii=False))
    return 0 if not blockers else 2


if __name__ == "__main__":
    raise SystemExit(main())
