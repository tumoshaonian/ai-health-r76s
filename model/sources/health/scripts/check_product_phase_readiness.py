from __future__ import annotations

import json
from pathlib import Path

from verify_product_data_gate import verify

ROOT = Path(__file__).resolve().parents[1]
STATE_JSON = ROOT / "reports" / "product_phase_readiness.json"
STATE_MD = ROOT / "reports" / "product_phase_readiness.md"


def main() -> int:
    gate = verify()
    ready = gate["status"] == "PASS" and gate["product_training_allowed"] is True
    state = {
        "phase": "Phase B formal product model",
        "status": "READY_FOR_FORMAL_TRAINING" if ready else "BLOCKED",
        "training_started": False,
        "product_model_complete": False,
        "gate": gate,
        "next_action": (
            "使用不可变 manifest 输入运行正式简单基线训练。"
            if ready
            else "先解决报告中的授权和产品数据错误；不得训练。"
        ),
    }
    STATE_JSON.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    STATE_MD.write_text(
        "\n".join(
            [
                "# Phase B 正式产品模型就绪状态",
                "",
                f"- 状态：{state['status']}",
                "- 正式训练已启动：否",
                "- 产品模型已完成：否",
                f"- 下一步：{state['next_action']}",
                "",
                "该入口只判断是否允许进入正式训练，不会绕过授权、质量或独立验证门禁。",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps(state, ensure_ascii=False, indent=2))
    return 0 if ready else 2


if __name__ == "__main__":
    raise SystemExit(main())
