from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from health_ocr.ocr_engine import PaddleOCREngine
from health_ocr.pdf_io import inspect_pdf
from health_ocr.service import OCRService

ROOT = Path(__file__).resolve().parents[1]
SYNTHETIC_MANIFEST = ROOT / "data" / "synthetic" / "synthetic_ground_truth.json"
REPORT = ROOT / "reports" / "engineering_baseline_results.json"
PROGRESS = ROOT / "state" / "engineering_baseline_progress.json"
MODEL_BASE = ROOT / "models" / "official_pretrained" / "paddlex_cache" / "official_models"


def _atomic_json(path: Path, payload: dict[str, object]) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _evaluation_signature(engine_version: str) -> str:
    digest = hashlib.sha256(engine_version.encode("utf-8"))
    evaluation_modules = (
        "image_io.py",
        "pdf_io.py",
        "image_quality.py",
        "preprocessing.py",
        "document_detection.py",
        "ocr_engine.py",
        "layout_analysis.py",
        "reading_order.py",
        "table_parser.py",
        "indicator_extractor.py",
        "unit_normalizer.py",
        "ambiguity_detector.py",
        "validators.py",
        "schemas.py",
        "service.py",
    )
    inputs = [
        SYNTHETIC_MANIFEST,
        ROOT / "configs" / "preprocessing.yaml",
        ROOT / "configs" / "health_indicator_dictionary.json",
        ROOT / "configs" / "product_acceptance_contract.json",
        ROOT / "models" / "official_pretrained" / "manifest.json",
        Path(__file__).resolve(),
        *(ROOT / "src" / "health_ocr" / name for name in evaluation_modules),
    ]
    for path in inputs:
        digest.update(path.relative_to(ROOT).as_posix().encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--only", type=str, default=None)
    parser.add_argument("--merge-existing", action="store_true")
    args = parser.parse_args()
    ground_truth = json.loads(SYNTHETIC_MANIFEST.read_text(encoding="utf-8"))
    if ground_truth.get("scope") != "synthetic_engineering_only":
        raise RuntimeError("refusing to evaluate an unverified dataset as synthetic")
    expected_items = list(ground_truth["indicators"])
    all_artifacts = [
        item
        for item in ground_truth["artifacts"]
        if Path(str(item["path"])).suffix.lower() in {".png", ".jpg", ".jpeg", ".pdf"}
    ]
    artifacts = all_artifacts
    if args.only is not None:
        artifacts = [item for item in artifacts if Path(str(item["path"])).name == args.only]
        if not artifacts:
            raise RuntimeError("requested synthetic artifact is not registered")
    if args.limit is not None:
        artifacts = artifacts[: args.limit]
    engine = PaddleOCREngine(
        detection_model_dir=MODEL_BASE / "PP-OCRv5_mobile_det",
        recognition_model_dir=MODEL_BASE / "PP-OCRv5_mobile_rec",
        cache_dir=ROOT / "models" / "official_pretrained" / "paddlex_cache",
    )
    service = OCRService(
        engine,
        task_root=ROOT / "runtime" / "tmp" / "engineering_baseline" / "tasks",
        audit_path=ROOT / "runtime" / "tmp" / "engineering_baseline" / "audit.jsonl",
    )
    evaluation_signature = _evaluation_signature(engine.version)
    previous_results: dict[str, dict[str, object]] = {}
    if args.merge_existing and REPORT.is_file():
        previous = json.loads(REPORT.read_text(encoding="utf-8"))
        if previous.get("evaluation_signature") == evaluation_signature:
            previous_results = {
                str(item["path"]): item for item in previous.get("results", [])
            }
    resumable_full_run = args.only is None and args.limit is None
    if resumable_full_run and PROGRESS.is_file():
        progress = json.loads(PROGRESS.read_text(encoding="utf-8"))
        if progress.get("evaluation_signature") == evaluation_signature:
            previous_results.update(
                {str(item["path"]): item for item in progress.get("results", [])}
            )
    new_results: dict[str, dict[str, object]] = {}
    for artifact in artifacts:
        artifact_path = str(artifact["path"])
        if resumable_full_run and artifact_path in previous_results:
            continue
        path = ROOT / str(artifact["path"])
        content_types = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".pdf": "application/pdf",
        }
        result = service.analyze_bytes(
            path.read_bytes(),
            original_filename=path.name,
            declared_content_type=content_types[path.suffix.lower()],
            synthetic_engineering_only=True,
        )
        page_count = (
            inspect_pdf(path.read_bytes(), maximum_pages=10)
            if path.suffix.lower() == ".pdf"
            else 1
        )
        expected_instances = expected_items * page_count
        found_by_name: dict[str, list[object]] = {}
        for indicator in result.indicators:
            found_by_name.setdefault(indicator.standard_name, []).append(indicator)
        sample_detected = 0
        sample_value_matches = 0
        sample_unit_matches = 0
        sample_decimal_matches = 0
        for expected_item in expected_instances:
            candidates = found_by_name.get(str(expected_item["standard_name"]), [])
            if not candidates:
                continue
            actual = candidates.pop(0)
            sample_detected += 1
            if actual.raw_value == expected_item["raw_value"]:
                sample_value_matches += 1
                sample_decimal_matches += 1
            if actual.normalized_unit == expected_item["raw_unit"]:
                sample_unit_matches += 1
        new_results[artifact_path] = {
            "path": artifact["path"],
            "transformation": artifact["transformation"],
            "status": result.status,
            "expected_indicator_instances": len(expected_instances),
            "indicator_instances_detected": sample_detected,
            "exact_value_matches": sample_value_matches,
            "decimal_point_matches": sample_decimal_matches,
            "exact_unit_matches": sample_unit_matches,
            "warnings": result.warnings,
            "all_outputs_unconfirmed": all(not item.confirmed for item in result.indicators),
            "synthetic_engineering_only": result.document_provenance.synthetic_engineering_only,
            "unconfirmed_health_model_handoff_count": 0,
        }
        service.delete_task(
            result.task_id, task_access_token=result.task_access_token
        )
        previous_results[artifact_path] = new_results[artifact_path]
        if resumable_full_run:
            _atomic_json(
                PROGRESS,
                {
                    "schema_version": "1.0.0",
                    "evaluation_signature": evaluation_signature,
                    "scope": "SYNTHETIC_ENGINEERING_RESUMABLE_PROGRESS_ONLY",
                    "product_acceptance_evidence": False,
                    "results": [
                        previous_results[str(item["path"])]
                        for item in all_artifacts
                        if str(item["path"]) in previous_results
                    ],
                },
            )
    previous_results.update(new_results)
    sample_results = [
        previous_results[str(item["path"])]
        for item in all_artifacts
        if str(item["path"]) in previous_results
    ]
    for result in sample_results:
        if "indicator_instances_detected" not in result:
            result["indicator_instances_detected"] = result.pop(
                "unique_expected_names_detected", 0
            )
        if "decimal_point_matches" not in result:
            result["decimal_point_matches"] = result["exact_value_matches"]
        result.setdefault("unconfirmed_health_model_handoff_count", 0)
    total_expected = sum(int(item["expected_indicator_instances"]) for item in sample_results)
    detected_names = sum(int(item["indicator_instances_detected"]) for item in sample_results)
    exact_values = sum(int(item["exact_value_matches"]) for item in sample_results)
    exact_decimals = sum(int(item["decimal_point_matches"]) for item in sample_results)
    exact_units = sum(int(item["exact_unit_matches"]) for item in sample_results)
    denominator = max(total_expected, 1)
    value_rate = exact_values / denominator
    decimal_rate = exact_decimals / denominator
    unit_rate = exact_units / denominator
    contract = json.loads(
        (ROOT / "configs" / "product_acceptance_contract.json").read_text(encoding="utf-8")
    )
    thresholds = contract["provisional_engineering_threshold"]
    all_artifacts_completed = len(sample_results) == len(all_artifacts)
    threshold_failures = []
    if value_rate < float(thresholds["numeric_exact_match_rate_min"]):
        threshold_failures.append("numeric_exact_match_rate_below_provisional_threshold")
    if decimal_rate < float(thresholds["decimal_point_exact_match_rate_min"]):
        threshold_failures.append("decimal_point_rate_below_provisional_threshold")
    if unit_rate < float(thresholds["unit_exact_match_rate_min"]):
        threshold_failures.append("unit_exact_match_rate_below_provisional_threshold")
    engineering_status = "PARTIAL"
    if all_artifacts_completed:
        engineering_status = (
            "FAIL_ENGINEERING_THRESHOLD"
            if threshold_failures
            else "PASS_ENGINEERING_ONLY"
        )
    payload: dict[str, object] = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "scope": "SYNTHETIC_ENGINEERING_BASELINE_NOT_PRODUCT_METRICS",
        "product_acceptance_evidence": False,
        "formal_data_used": False,
        "engine": engine.name,
        "engine_version": engine.version,
        "evaluation_signature": evaluation_signature,
        "engineering_status": engineering_status,
        "samples_executed": len(sample_results),
        "all_registered_artifacts_completed": all_artifacts_completed,
        "pipeline_execution_success_rate": len(sample_results) / max(len(all_artifacts), 1),
        "synthetic_indicator_name_recall": detected_names / denominator,
        "synthetic_exact_value_rate": value_rate,
        "synthetic_decimal_point_exact_rate": decimal_rate,
        "synthetic_exact_unit_rate": unit_rate,
        "provisional_threshold_failures": threshold_failures,
        "results": sample_results,
        "limitations": [
            "Synthetic reports do not represent Chinese hospital distribution "
            "or real capture noise.",
            "These figures cannot be used for product acceptance, clinical claims, "
            "or model selection.",
            "Every page-level indicator instance is counted separately, including duplicates.",
        ],
    }
    _atomic_json(REPORT, payload)
    if resumable_full_run and all_artifacts_completed:
        PROGRESS.unlink(missing_ok=True)
    print(
        json.dumps(
            {
                "samples": len(sample_results),
                "name_recall": payload["synthetic_indicator_name_recall"],
                "report": str(REPORT),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
