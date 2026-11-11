"""Run ten deterministic V3 software conversations with real TTS and temporary SQLite."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.storage import Storage
from tts.melo import TTS
from voicebox.led import MockLED
from voicebox.state_machine import TTS_PHRASES, VoiceStateMachine


class NeverPressedButton:
    def wait_press(self, timeout=None):
        return False

    def is_pressed(self):
        return False


class ScriptedSpeech:
    def __init__(self, utterances):
        self.utterances = list(utterances)

    def listen(self, silence_seconds, timeout, cancel_check):
        return self.utterances.pop(0)


SCENARIOS = [
    {"kind": "confirm", "speech": ["妈妈血压120/80", "对"]},
    {"kind": "confirm", "speech": ["爸爸血糖5.6", "嗯"]},
    {"kind": "confirm", "speech": ["奶奶血压135/88血糖6.2", "可以"]},
    {"kind": "confirm", "speech": ["爷爷血压130/85", "行"]},
    {"kind": "confirm", "speech": ["姐姐血糖5.2", "好的"]},
    {"kind": "confirm", "speech": ["弟弟血压118/76", "是的"]},
    {"kind": "deny", "speech": ["外公血糖7.1", "不对", "外公血糖6.1", "没错"]},
    {"kind": "deny", "speech": ["外婆血压140/90", "错了", "外婆血压130/80", "对"]},
    {"kind": "timeout", "speech": ["哥哥血糖5.8", None]},
    {"kind": "timeout", "speech": ["妹妹血压110/70", "未识别短语"]},
]


def main() -> int:
    temp_root = ROOT / ".tmp"
    temp_root.mkdir(exist_ok=True)
    tts = TTS(
        ROOT / "models" / "sherpa" / "vits-melo-tts-zh_en",
        play=lambda samples, rate: None,
    )
    tts.precache(tuple(TTS_PHRASES.values()))
    results = []
    with tempfile.TemporaryDirectory(prefix="v3-pipeline-", dir=temp_root) as directory:
        directory_path = Path(directory)
        reminders = directory_path / "reminders.json"
        reminders.write_text("[]\n", encoding="utf-8")
        storage = Storage(directory_path / "healthbox.db")
        for index, scenario in enumerate(SCENARIOS, 1):
            before = len(storage.list_records())
            machine = VoiceStateMachine(
                ScriptedSpeech(scenario["speech"]),
                storage.save,
                NeverPressedButton(),
                MockLED(),
                tts,
                reminders,
            )
            machine._run_interaction()
            after = len(storage.list_records())
            stored = after - before
            expected_store = scenario["kind"] != "timeout"
            results.append(
                {
                    "run": index,
                    "kind": scenario["kind"],
                    "stored_records": stored,
                    "passed": (stored > 0) == expected_store and not machine.led.lit,
                }
            )
        total_records = len(storage.list_records())
    report = {
        "passed": all(item["passed"] for item in results),
        "classification": "software simulation; not real-person acceptance evidence",
        "runs": len(results),
        "confirm_runs": sum(item["kind"] == "confirm" for item in results),
        "deny_runs": sum(item["kind"] == "deny" for item in results),
        "timeout_runs": sum(item["kind"] == "timeout" for item in results),
        "stored_records": total_records,
        "temporary_database_removed": True,
        "real_tts_synthesis_used": True,
        "results": results,
    }
    output = ROOT / "reports" / "v3_software_pipeline_smoke.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
