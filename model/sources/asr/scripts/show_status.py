from pathlib import Path
root = Path(__file__).resolve().parents[1]
state = root / "LOOP_STATE.md"
print(state.read_text(encoding="utf-8") if state.exists() else "LOOP_STATE.md 不存在")
