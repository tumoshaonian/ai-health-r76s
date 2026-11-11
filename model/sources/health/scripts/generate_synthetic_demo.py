from __future__ import annotations

import argparse
import json
from pathlib import Path

from health_model.synthetic_demo import (
    DEMO_DISCLAIMER,
    DEMO_SCOPE,
    POPULATION_PROFILE,
    demo_dataset_manifest,
    generate_synthetic_demo,
    write_json,
)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "synthetic_demo" / "synthetic_health_demo.csv"
MANIFEST = ROOT / "reports" / "synthetic_demo_dataset_manifest.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=DEMO_DISCLAIMER)
    parser.add_argument("--rows", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=20260803)
    args = parser.parse_args()
    frame = generate_synthetic_demo(rows=args.rows, seed=args.seed)
    DATA.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(DATA, index=False)
    manifest = demo_dataset_manifest(
        DATA,
        frame,
        args.seed,
        display_path=DATA.relative_to(ROOT).as_posix(),
    )
    write_json(MANIFEST, manifest)
    print(
        json.dumps(
            {
                "status": "GENERATED_SYNTHETIC_DEMO_ONLY",
                "scope": DEMO_SCOPE,
                "population_profile": POPULATION_PROFILE,
                "rows": len(frame),
                "data": DATA.relative_to(ROOT).as_posix(),
                "manifest": MANIFEST.relative_to(ROOT).as_posix(),
                "disclaimer": DEMO_DISCLAIMER,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
