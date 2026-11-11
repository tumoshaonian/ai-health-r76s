from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL_ROOT = ROOT / "models" / "official_pretrained"
CACHE_ROOT = MODEL_ROOT / "paddlex_cache"
DETECTION_MODEL = "PP-OCRv5_mobile_det"
RECOGNITION_MODEL = "PP-OCRv5_mobile_rec"
BOS_BASE = (
    "https://paddle-model-ecology.bj.bcebos.com/"
    "paddlex/official_inference_model/paddle3.0.0"
)


def _file_record(path: Path, model_dir: Path) -> dict[str, object]:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {
        "path": path.relative_to(model_dir).as_posix(),
        "size_bytes": path.stat().st_size,
        "sha256": digest.hexdigest(),
    }


def main() -> int:
    MODEL_ROOT.mkdir(parents=True, exist_ok=True)
    CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    os.environ["PADDLE_PDX_CACHE_HOME"] = str(CACHE_ROOT)
    os.environ["PADDLE_PDX_MODEL_SOURCE"] = "bos"
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    from paddleocr import PaddleOCR
    from paddlex.inference.utils.official_models import official_models

    for model_name in (DETECTION_MODEL, RECOGNITION_MODEL):
        official_models[model_name]
    PaddleOCR(
        text_detection_model_name=DETECTION_MODEL,
        text_detection_model_dir=(
            "models/official_pretrained/paddlex_cache/official_models/"
            f"{DETECTION_MODEL}"
        ),
        text_recognition_model_name=RECOGNITION_MODEL,
        text_recognition_model_dir=(
            "models/official_pretrained/paddlex_cache/official_models/"
            f"{RECOGNITION_MODEL}"
        ),
        device="cpu",
        enable_mkldnn=False,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )
    models = []
    for model_name in (DETECTION_MODEL, RECOGNITION_MODEL):
        model_dir = CACHE_ROOT / "official_models" / model_name
        if not model_dir.is_dir():
            raise RuntimeError(f"downloaded model directory missing: {model_name}")
        files = [
            _file_record(path, model_dir)
            for path in sorted(item for item in model_dir.rglob("*") if item.is_file())
        ]
        if not files:
            raise RuntimeError(f"downloaded model directory empty: {model_name}")
        models.append(
            {
                "name": model_name,
                "purpose": (
                    "text_detection" if model_name == DETECTION_MODEL else "text_recognition"
                ),
                "source_url": f"{BOS_BASE}/{model_name}_infer.tar",
                "resolved_local_dir": model_dir.relative_to(ROOT).as_posix(),
                "size_bytes": sum(int(record["size_bytes"]) for record in files),
                "files": files,
            }
        )
    manifest = {
        "schema_version": "1.0.0",
        "scope": "official_pretrained_engineering_baseline_only",
        "product_model": False,
        "download_completed_at": datetime.now(UTC).isoformat(),
        "download_source": "PaddleX official BOS host selected explicitly",
        "paddleocr_version": importlib.metadata.version("paddleocr"),
        "paddlepaddle_version": importlib.metadata.version("paddlepaddle"),
        "upstream_repository": "https://github.com/PaddlePaddle/PaddleOCR",
        "upstream_repository_license": "Apache-2.0",
        "model_weight_license_review": "PENDING_LEGAL_CONFIRMATION",
        "cpu_inference_configuration": {
            "device": "cpu",
            "enable_mkldnn": False,
            "reason": "PaddlePaddle 3.3.x known oneDNN PIR regression on CPU",
        },
        "models": models,
    }
    target = MODEL_ROOT / "manifest.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(target)
    print(json.dumps({"models": len(models), "manifest": str(target)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
