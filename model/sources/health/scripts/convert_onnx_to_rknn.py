from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import uuid
from pathlib import Path

import onnx

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_OUTPUT = (ROOT / "deploy" / "rknn").resolve()
PRODUCT_OUTPUT = (ROOT / "deploy" / "product_candidates" / "rknn").resolve()
PRODUCT_ONNX = (ROOT / "deploy" / "product_candidates" / "onnx").resolve()
PRODUCT_CALIBRATION = (ROOT / "artifacts" / "rknn_calibration" / "product").resolve()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_output_path(value: str, *, product: bool = False) -> Path:
    output = Path(value).resolve()
    allowed = PRODUCT_OUTPUT if product else ALLOWED_OUTPUT
    if allowed not in output.parents or output.suffix.casefold() != ".rknn":
        raise ValueError(f"输出必须是 {allowed}/ 下的 .rknn 文件")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(
        description="使用 Rockchip RKNN Toolkit2 转换真实 ONNX；不会伪造转换结果。"
    )
    parser.add_argument("--onnx", required=True)
    parser.add_argument("--dataset", required=True, help="真实校准 .npy 路径列表")
    parser.add_argument("--output", required=True)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--product", action="store_true", help="转换正式产品 ONNX 候选")
    args = parser.parse_args()

    onnx_path = Path(args.onnx).resolve()
    dataset_path = Path(args.dataset).resolve()
    output_path = safe_output_path(args.output, product=args.product)
    conversion_manifest = output_path.with_suffix(".conversion.json")
    if not onnx_path.is_file() or not dataset_path.is_file():
        raise SystemExit("ONNX 或校准列表不存在")
    if (output_path.exists() or conversion_manifest.exists()) and not args.overwrite:
        raise SystemExit("RKNN 或转换 manifest 已存在；未指定 --overwrite")
    if args.product:
        if args.overwrite:
            raise SystemExit("正式产品 RKNN 禁止覆盖；请使用新的运行目录")
        if PRODUCT_ONNX not in onnx_path.parents:
            raise SystemExit("正式转换的 ONNX 不在产品候选目录")
        if PRODUCT_CALIBRATION not in dataset_path.parents:
            raise SystemExit("正式转换的校准列表不在隔离的产品校准目录")
        marker_text = f"{onnx_path.as_posix()} {dataset_path.as_posix()}".casefold()
        if any(marker in marker_text for marker in ["synthetic", "nhanes", "engineering"]):
            raise SystemExit("正式转换拒绝工程、NHANES 或合成输入")
    onnx.checker.check_model(onnx.load(onnx_path))
    try:
        from rknn.api import RKNN
    except ImportError as exc:
        raise SystemExit("未安装受控版本 RKNN Toolkit2；未生成任何 .rknn。") from exc
    try:
        toolkit_version = importlib.metadata.version("rknn-toolkit2")
    except importlib.metadata.PackageNotFoundError as exc:
        if args.product:
            raise SystemExit("无法记录受控 RKNN Toolkit2 版本；未生成正式 .rknn") from exc
        toolkit_version = "unavailable-engineering-only"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_output = output_path.with_name(f".{output_path.stem}.{uuid.uuid4().hex}.tmp.rknn")
    temporary_manifest = conversion_manifest.with_name(
        f".{conversion_manifest.stem}.{uuid.uuid4().hex}.tmp.json"
    )
    output_created = False
    rknn = RKNN(verbose=True)
    try:
        if (
            rknn.config(
                target_platform="rk3568",
                quantized_dtype="asymmetric_quantized-8",
            )
            != 0
        ):
            raise RuntimeError("rknn.config 失败")
        if rknn.load_onnx(model=str(onnx_path)) != 0:
            raise RuntimeError("rknn.load_onnx 失败")
        if rknn.build(do_quantization=True, dataset=str(dataset_path)) != 0:
            raise RuntimeError("rknn.build 失败")
        if rknn.export_rknn(str(temporary_output)) != 0:
            raise RuntimeError("rknn.export_rknn 失败")
        temporary_output.replace(output_path)
        output_created = True
        manifest_payload = {
            "schema_version": "1.0.0",
            "status": "CONVERTED_NOT_DEVICE_VALIDATED",
            "scope": (
                "商业授权中国目标人群正式模型 / RKNN转换候选 / 未实机验收"
                if args.product
                else "工程 RKNN 转换 / 非产品模型"
            ),
            "target_platform": "rk3568",
            "product_conversion": bool(args.product),
            "candidate_only": bool(args.product),
            "product_model_complete": False,
            "toolkit": "RKNN Toolkit2",
            "toolkit_version": toolkit_version,
            "quantization": {
                "enabled": True,
                "dtype": "asymmetric_quantized-8",
            },
            "onnx_file": onnx_path.relative_to(ROOT).as_posix(),
            "onnx_sha256": _sha256(onnx_path),
            "dataset_list_file": dataset_path.relative_to(ROOT).as_posix(),
            "dataset_list_sha256": _sha256(dataset_path),
            "rknn_file": output_path.relative_to(ROOT).as_posix(),
            "rknn_sha256": _sha256(output_path),
            "contains_raw_health_values": False,
        }
        temporary_manifest.write_text(
            json.dumps(manifest_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary_manifest.replace(conversion_manifest)
    except Exception:
        if temporary_output.is_file():
            temporary_output.unlink()
        if temporary_manifest.is_file():
            temporary_manifest.unlink()
        if args.product and output_created and output_path.is_file():
            output_path.unlink()
        raise
    finally:
        rknn.release()
    print(json.dumps(manifest_payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
