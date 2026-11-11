from __future__ import annotations

import argparse
import json
from pathlib import Path

from verify_product_data_gate import DATA_MANIFEST, verify

from health_model.formal_mlp import P2MLPConfig, train_formal_p2_mlp

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_JSON = ROOT / "reports" / "product_p2_mlp_training_latest.json"
OUTPUT_MD = ROOT / "reports" / "product_p2_mlp_training_latest.md"
DEFAULT_APPROVAL = ROOT / "docs" / "compliance" / "model_selection_approval.json"


def write_output(result: dict) -> None:
    OUTPUT_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# Phase B P2 静态 MLP 实验训练",
        "",
        f"- 状态：{result['status']}",
        f"- 训练已启动：{'是' if result.get('training_started', False) else '否'}",
        "- 正式模型选择完成：否",
        "- 产品模型完成：否",
        f"- 原因：{result.get('reason', 'P2 MLP实验候选完成；尚未选模')}",
        f"- 恢复目录：{result.get('resume_dir') or '无'}",
        "",
        "该入口只产生 P2 实验候选。不得把训练成功、指标或 checkpoint 解释为正式模型已入选或产品已完成。",
        "",
        "## 错误",
        "",
    ]
    lines.extend(f"- {error}" for error in result.get("errors", []))
    OUTPUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="训练正式数据 P2 静态 MLP 实验候选；需通过产品数据、简单基线和实验批准门禁。"
    )
    parser.add_argument("--candidate-manifest")
    parser.add_argument("--approval", default=str(DEFAULT_APPROVAL.relative_to(ROOT)))
    parser.add_argument("--resume-dir")
    parser.add_argument("--max-epochs", type=int, default=50)
    parser.add_argument("--patience", type=int, default=8)
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--learning-rate", type=float, default=1e-3)
    parser.add_argument("--weight-decay", type=float, default=1e-3)
    parser.add_argument("--hidden-size-1", type=int, default=32)
    parser.add_argument("--hidden-size-2", type=int, default=16)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--stop-after-epoch",
        type=int,
        help="在保存指定 epoch checkpoint 后受控停止，用于维护和恢复演练。",
    )
    args = parser.parse_args()
    config = P2MLPConfig(
        max_epochs=args.max_epochs,
        patience=args.patience,
        batch_size=args.batch_size,
        learning_rate=args.learning_rate,
        weight_decay=args.weight_decay,
        hidden_sizes=(args.hidden_size_1, args.hidden_size_2),
        seed=args.seed,
    )
    try:
        result = train_formal_p2_mlp(
            ROOT,
            DATA_MANIFEST,
            ROOT / args.candidate_manifest if args.candidate_manifest else None,
            verify(),
            ROOT / args.approval,
            config,
            resume_dir=Path(args.resume_dir) if args.resume_dir else None,
            stop_after_epoch=args.stop_after_epoch,
        )
    except Exception as exc:  # noqa: BLE001 - persist unexpected training failure truthfully
        result = {
            "status": "FAILED",
            "phase": "P2",
            "training_started": True,
            "candidate_only": True,
            "formal_model_selection_complete": False,
            "product_model_complete": False,
            "reason": "P2 MLP 训练异常中止；保留已写入的 epoch checkpoint",
            "errors": [f"{type(exc).__name__}: {exc}"],
            "resume_dir": args.resume_dir,
        }
    write_output(result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] == "P2_MLP_EXPERIMENT_CANDIDATE_COMPLETE":
        return 0
    return 3 if result["status"] in {"INTERRUPTED", "FAILED"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
