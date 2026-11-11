from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from health_model import BASELINE_SCOPE
from health_model.api import BatchInput, HealthInput, predict_one


def predict_payload(payload: Any) -> dict:
    if isinstance(payload, list):
        batch = BatchInput(records=[HealthInput.model_validate(item) for item in payload])
        return {
            "scope": BASELINE_SCOPE,
            "results": [predict_one(record) for record in batch.records],
        }
    record = HealthInput.model_validate(payload)
    return predict_one(record)


def main() -> int:
    parser = argparse.ArgumentParser(description="本机 NHANES 工程基线推理 CLI；不构成医疗诊断。")
    parser.add_argument(
        "--input",
        default="-",
        help="UTF-8 JSON 文件；默认 '-' 从 stdin 读取，避免参数暴露健康数据。",
    )
    parser.add_argument(
        "--output",
        help="可选 UTF-8 JSON 输出文件；默认写 stdout。",
    )
    args = parser.parse_args()
    try:
        text = (
            sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
        )
        result = predict_payload(json.loads(text))
    except (OSError, json.JSONDecodeError, TypeError, ValidationError, ValueError) as exc:
        print(f"INPUT_ERROR: {exc}", file=sys.stderr)
        return 2
    output = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
    else:
        sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
