from __future__ import annotations

import argparse
import json
from pathlib import Path

from verify_product_data_gate import DATA_MANIFEST, verify

from health_model.formal_xgboost import P1XGBoostConfig, train_formal_p1_xgboost

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_JSON = ROOT / "reports" / "product_p1_xgboost_training_latest.json"
OUTPUT_MD = ROOT / "reports" / "product_p1_xgboost_training_latest.md"
DEFAULT_APPROVAL = ROOT / "docs" / "compliance" / "model_selection_approval.json"


def write_output(result: dict) -> None:
    OUTPUT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# Phase B P1 XGBoost 实验训练",
        "",
        f"- 状态：{result['status']}",
        f"- 训练已启动：{'是' if result.get('training_started', False) else '否'}",
        "- 正式模型选择完成：否",
        "- 产品模型完成：否",
        f"- 原因：{result.get('reason', 'P1 XGBoost实验候选完成；尚未选模')}",
        f"- 恢复目录：{result.get('resume_dir') or '无'}",
        "",
        "P1 完成只产生实验候选，不代表模型入选、产品验证完成或允许上线。",
        "",
        "## 错误",
        "",
    ]
    lines.extend(f"- {error}" for error in result.get("errors", []))
    OUTPUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="训练正式数据 P1 XGBoost 实验候选；需通过产品数据、简单基线和P1批准门禁。"
    )
    parser.add_argument("--candidate-manifest")
    parser.add_argument("--approval", default=str(DEFAULT_APPROVAL.relative_to(ROOT)))
    parser.add_argument("--resume-dir")
    parser.add_argument("--max-rounds", type=int, default=250)
    parser.add_argument("--patience", type=int, default=20)
    parser.add_argument("--max-depth", type=int, default=3)
    parser.add_argument("--learning-rate", type=float, default=0.05)
    parser.add_argument("--min-child-weight", type=float, default=5.0)
    parser.add_argument("--subsample", type=float, default=0.8)
    parser.add_argument("--colsample-bytree", type=float, default=0.8)
    parser.add_argument("--reg-lambda", type=float, default=1.0)
    parser.add_argument("--nthread", type=int, default=4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--stop-after-round",
        type=int,
        help="在指定 boosting round 完整 Booster 落盘后受控停止。",
    )
    args = parser.parse_args()
    config = P1XGBoostConfig(
        max_rounds=args.max_rounds,
        patience=args.patience,
        max_depth=args.max_depth,
        learning_rate=args.learning_rate,
        min_child_weight=args.min_child_weight,
        subsample=args.subsample,
        colsample_bytree=args.colsample_bytree,
        reg_lambda=args.reg_lambda,
        nthread=args.nthread,
        seed=args.seed,
    )
    try:
        result = train_formal_p1_xgboost(
            ROOT,
            DATA_MANIFEST,
            ROOT / args.candidate_manifest if args.candidate_manifest else None,
            verify(),
            ROOT / args.approval,
            config,
            resume_dir=Path(args.resume_dir) if args.resume_dir else None,
            stop_after_round=args.stop_after_round,
        )
    except Exception as exc:  # noqa: BLE001 - persist unexpected training failure truthfully
        result = {
            "status": "FAILED",
            "phase": "P1",
            "training_started": True,
            "candidate_only": True,
            "formal_model_selection_complete": False,
            "product_model_complete": False,
            "reason": "P1 XGBoost 训练异常中止；保留已写入的 round checkpoint",
            "errors": [f"{type(exc).__name__}: {exc}"],
            "resume_dir": args.resume_dir,
        }
    write_output(result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] == "P1_XGBOOST_EXPERIMENT_CANDIDATE_COMPLETE":
        return 0
    return 3 if result["status"] in {"INTERRUPTED", "FAILED"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
