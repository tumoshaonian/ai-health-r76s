from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from health_ocr.api import create_app
from health_ocr.ocr_engine import PaddleOCREngine
from health_ocr.service import OCRService

ROOT = Path(__file__).resolve().parents[2]
MODEL_BASE = ROOT / "models" / "official_pretrained" / "paddlex_cache" / "official_models"
CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".pdf": "application/pdf",
}
PLACEHOLDER_TOKEN = "replace-with-a-random-local-token"  # noqa: S105
PLACEHOLDER_DATA_KEY = "replace-with-base64url-32-byte-random-key"  # noqa: S105


def _require_data_key() -> None:
    value = os.getenv("HEALTH_OCR_DATA_KEY", "")
    if not value or value == PLACEHOLDER_DATA_KEY:
        raise SystemExit(
            "HEALTH_OCR_DATA_KEY must be a base64url-encoded random 32-byte key"
        )


def _engine() -> PaddleOCREngine:
    return PaddleOCREngine(
        detection_model_dir=MODEL_BASE / "PP-OCRv5_mobile_det",
        recognition_model_dir=MODEL_BASE / "PP-OCRv5_mobile_rec",
        cache_dir=ROOT / "models" / "official_pretrained" / "paddlex_cache",
    )


def is_registered_synthetic(path: Path) -> bool:
    manifest_path = ROOT / "data" / "synthetic" / "synthetic_ground_truth.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    resolved = path.resolve()
    return any(
        (ROOT / str(record["path"])).resolve() == resolved
        and record.get("synthetic_engineering_only") is True
        for record in manifest["artifacts"]
    )


def _atomic_output(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(prog="health-ocr")
    subparsers = parser.add_subparsers(dest="command", required=True)
    analyze = subparsers.add_parser("analyze")
    analyze.add_argument("input", type=Path)
    analyze.add_argument("--output", required=True, type=Path)
    analyze.add_argument("--synthetic-engineering-only", action="store_true")
    serve = subparsers.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1", choices=["127.0.0.1", "::1"])
    serve.add_argument("--port", default=8765, type=int)
    args = parser.parse_args()
    _require_data_key()
    if args.command == "analyze":
        source = args.input.resolve()
        suffix = source.suffix.lower()
        if suffix not in CONTENT_TYPES or not source.is_file():
            raise SystemExit("unsupported or missing input file")
        if args.synthetic_engineering_only and not is_registered_synthetic(source):
            raise SystemExit(
                "synthetic flag is allowed only for hash-registered generated fixtures"
            )
        service = OCRService(_engine())
        result = service.analyze_bytes(
            source.read_bytes(),
            original_filename=source.name,
            declared_content_type=CONTENT_TYPES[suffix],
            synthetic_engineering_only=args.synthetic_engineering_only,
        )
        _atomic_output(
            args.output.resolve(),
            {
                "schema_version": "1.0.0",
                "task_id": result.task_id,
                "status": str(result.status),
                "requires_confirmation": True,
                "health_values_in_output": False,
                "encrypted_task_storage": True,
            },
        )
        print(json.dumps({"task_id": result.task_id, "status": result.status}))
        return 0
    token = os.getenv("HEALTH_OCR_LOCAL_TOKEN", "")
    if len(token) < 24 or token == PLACEHOLDER_TOKEN:
        raise SystemExit(
            "HEALTH_OCR_LOCAL_TOKEN must be a non-placeholder secret of 24+ characters"
        )
    import uvicorn

    app = create_app(service=OCRService(_engine()), local_token=token)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning", access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
