"""Generate the fixed 60-utterance three-participant field recording plan."""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "eval" / "family_health_prompts.jsonl"
BASE = [
    "我今天血压一百二十比八十",
    "我昨天高压一百三十低压八十五",
    "我今天空腹血糖六点五",
    "我昨天餐后血糖七点二",
    "我今天心率七十二次每分钟",
    "我刚才脉搏八十八次每分钟",
    "我今天体温三十六点五度",
    "我昨晚体温三十七点二度",
    "我今天体重六十五公斤",
    "我现在体重一百二十斤",
    "我身高一百七十五厘米",
    "我身高一米七八",
    "我今天血压一百一十八比七十六，心率七十",
    "我今天血糖五点九，体重五十五公斤",
    "我昨天体温三十六点八度",
    "我前天心率六十五次每分钟",
    "我前天血糖八点一",
    "我今天血压一百二十五比八十二",
    "我今天体温三十七度",
    "我今天心率一百零二次每分钟",
]


def main() -> int:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "id": f"family_{participant}_{index:02d}",
            "participant": participant,
            "prompt_index": index,
            "text": text,
            "status": "awaiting_real_recording",
        }
        for participant in ("p01", "p02", "p03")
        for index, text in enumerate(BASE, start=1)
    ]
    OUTPUT.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    print(f"wrote {len(rows)} prompts to {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
