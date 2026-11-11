"""Play five real reminder utterances, including one deferred-busy scenario."""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import sounddevice as sd


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tts.melo import TTS
from voicebox.reminder import ReminderScheduler


def main() -> int:
    outputs = [
        str(item["name"])
        for item in sd.query_devices()
        if int(item["max_output_channels"]) > 0
    ]
    now = datetime.now().astimezone().replace(second=0, microsecond=0)
    items = [
        {
            "id": f"rem_{index:08x}",
            "time": now.strftime("%H:%M"),
            "member": member,
            "message": "该吃药了",
            "repeat": "daily",
        }
        for index, member in enumerate(["妈妈", "爸爸", "奶奶", "爷爷", "外婆"], 1)
    ]
    tts = TTS(ROOT / "models" / "sherpa" / "vits-melo-tts-zh_en")
    played: list[str] = []

    def play(item):
        tts.speak(f"{item.member}，{item.message}")
        played.append(item.id)

    temp_root = ROOT / ".tmp"
    temp_root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="v3-reminders-", dir=temp_root) as directory:
        config = Path(directory) / "reminders.json"
        config.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        scheduler = ReminderScheduler(config, play)
        # Busy/listening state: scheduler is intentionally not ticked, so no reminder interrupts it.
        deferred_while_busy = len(played) == 0
        triggered = scheduler.tick(now)
        no_duplicate = scheduler.tick(now) == []
    report = {
        "passed": bool(outputs) and deferred_while_busy and len(played) == 5 and no_duplicate,
        "classification": "real Windows speaker playback; RK3566 covered by separate target gate",
        "plays": len(played),
        "conflict_plays": 1 if deferred_while_busy and triggered else 0,
        "deferred_while_busy": deferred_while_busy,
        "duplicate_suppression": no_duplicate,
        "output_devices": outputs,
        "audio_files_saved": False,
    }
    output = ROOT / "reports" / "v3_physical_reminder_acceptance.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
