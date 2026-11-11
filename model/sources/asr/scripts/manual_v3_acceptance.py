"""Interactive ten-run real-person acceptance; PCM stays in memory and is never saved."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.storage import Storage
from runtime.asr_engine import DEFAULT_MODEL, MEASUREMENT_ENDPOINT, StreamingModel
from tts.melo import TTS
from voicebox.audio import MicrophoneSpeechInput
from voicebox.led import MockLED
from voicebox.state_machine import State, VoiceStateMachine


class NeverPressedButton:
    def wait_press(self, timeout=None):
        return False

    def is_pressed(self):
        return False


SCENARIOS = [
    ("confirm", "说：妈妈血压一百二十比八十；回读后说：对"),
    ("confirm", "说：爸爸血糖五点六；回读后说：嗯"),
    ("confirm", "说：奶奶血压一百三十五比八十八；回读后说：可以"),
    ("confirm", "说：爷爷血糖六点二；回读后说：好的"),
    ("confirm", "说：姐姐血压一百一十八比七十六；回读后说：是的"),
    ("confirm", "说：弟弟血糖五点二；回读后说：没错"),
    ("deny", "先说：外公血糖七点一；回读后说：不对；再说：外公血糖六点一；然后说：对"),
    ("deny", "先说：外婆血压一百四十比九十；回读后说：错了；再说：外婆血压一百三十比八十；然后说：对"),
    ("timeout", "说：哥哥血糖五点八；回读后保持安静五秒"),
    ("timeout", "说：妹妹血压一百一十比七十；回读后保持安静五秒"),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--operator", required=True)
    parser.add_argument("--device-id", required=True)
    args = parser.parse_args()
    consent = input("本测试不保存音频。确认本人同意进行10次麦克风测试？输入 YES：").strip()
    if consent != "YES":
        print("未获得明确同意，测试取消。")
        return 2

    model = StreamingModel(DEFAULT_MODEL, "cpu", endpoint_profile=MEASUREMENT_ENDPOINT)
    speech = MicrophoneSpeechInput(model)
    tts = TTS(ROOT / "models" / "sherpa" / "vits-melo-tts-zh_en")
    temp_root = ROOT / ".tmp"
    temp_root.mkdir(exist_ok=True)
    results = []
    with tempfile.TemporaryDirectory(prefix="v3-manual-", dir=temp_root) as directory:
        base = Path(directory)
        reminders = base / "reminders.json"
        reminders.write_text("[]\n", encoding="utf-8")
        storage = Storage(base / "healthbox.db")
        for index, (kind, instruction) in enumerate(SCENARIOS, 1):
            input(f"\n第 {index}/10 次（{kind}）：{instruction}\n准备好后按 Enter：")
            before = len(storage.list_records())
            machine = VoiceStateMachine(
                speech,
                storage.save,
                NeverPressedButton(),
                MockLED(),
                tts,
                reminders,
            )
            machine._run_interaction()
            stored = len(storage.list_records()) - before
            expected_store = kind != "timeout"
            passed = (stored > 0) == expected_store and not machine.led.lit
            results.append({"run": index, "kind": kind, "stored_records": stored, "passed": passed})
            print(f"结果：{'通过' if passed else '失败'}，新增记录 {stored} 条")
    report = {
        "passed": all(item["passed"] for item in results),
        "classification": "real-person microphone and speaker acceptance",
        "operator": args.operator,
        "device_id": args.device_id,
        "consent_confirmed": True,
        "completed_at": datetime.now().astimezone().isoformat(),
        "runs": 10,
        "confirm_runs": 6,
        "deny_runs": 2,
        "timeout_runs": 2,
        "audio_saved": False,
        "temporary_database_removed": True,
        "results": results,
    }
    output = ROOT / "reports" / "v3_manual_voice_acceptance.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"验收报告：{output}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
