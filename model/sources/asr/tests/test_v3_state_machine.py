from __future__ import annotations

import json
import threading

from voicebox.led import MockLED
from voicebox.state_machine import State, VoiceStateMachine


class Button:
    def wait_press(self, timeout=None):
        return False

    def is_pressed(self):
        return False


class Speech:
    def __init__(self, values):
        self.values = list(values)
        self.calls = []

    def listen(self, silence_seconds, timeout, cancel_check):
        self.calls.append((silence_seconds, timeout))
        return self.values.pop(0)


class FakeTTS:
    def __init__(self, fail_text=None, fail_count=0):
        self.spoken = []
        self.fail_text = fail_text
        self.fail_count = fail_count

    def speak(self, text):
        self.spoken.append(text)
        if text == self.fail_text and self.fail_count:
            self.fail_count -= 1
            raise RuntimeError("tts failure")


def machine(tmp_path, speech, storage, tts=None):
    reminder = tmp_path / "reminders.json"
    reminder.write_text(json.dumps([]), encoding="utf-8")
    return VoiceStateMachine(speech, storage, Button(), MockLED(), tts or FakeTTS(), reminder)


def test_full_confirmation_stores_two_records(tmp_path):
    stored = []
    flow = machine(tmp_path, Speech(["妈妈血压120/80血糖5.6", "对"]), lambda record: stored.append(record) or True)
    flow._run_interaction()
    assert [record["metric"] for record in stored] == ["blood_pressure", "blood_glucose"]
    assert flow.tts.spoken[-1] == "已录入"
    assert flow.state is State.STORING


def test_deny_restarts_then_confirms(tmp_path):
    stored = []
    flow = machine(tmp_path, Speech(["妈妈血糖5.6", "不对", "爸爸血糖6.1", "好的"]), lambda record: stored.append(record) or True)
    flow._run_interaction()
    assert stored[0]["member"] == "爸爸"
    assert "请重说" in flow.tts.spoken


def test_no_result_retries_and_timeout_never_stores(tmp_path):
    stored = []
    flow = machine(tmp_path, Speech(["今天天气好", "妈妈血糖5.6", None]), lambda record: stored.append(record) or True)
    flow._run_interaction()
    assert stored == []
    assert "没听清，请重说" in flow.tts.spoken
    assert flow.tts.spoken[-1] == "已取消"


def test_storage_failure_and_tts_retry_return_error(tmp_path):
    tts = FakeTTS(fail_text="妈妈血糖五点六，对吗？", fail_count=1)
    flow = machine(tmp_path, Speech(["妈妈血糖5.6", "对"]), lambda record: False, tts)
    flow._run_interaction()
    assert tts.spoken.count("妈妈血糖五点六，对吗？") == 2
    assert tts.spoken[-1] == "出错了"


def test_fifty_session_lifecycles(tmp_path):
    for _ in range(50):
        stored = []
        flow = machine(tmp_path, Speech(["妈妈血糖5.6", "对"]), lambda record: stored.append(record) or True)
        flow._run_interaction()
        assert len(stored) == 1
        assert not flow.led.lit


def test_asr_failure_is_caught_and_machine_returns_idle(tmp_path):
    class ExplodingSpeech:
        def listen(self, silence_seconds, timeout, cancel_check):
            raise RuntimeError("asr failure")

    class OneShotButton:
        def __init__(self):
            self.calls = 0
            self.machine = None

        def wait_press(self, timeout=None):
            self.calls += 1
            if self.calls == 1:
                return True
            self.machine.shutdown()
            return False

        def is_pressed(self):
            return False

    reminder = tmp_path / "reminders.json"
    reminder.write_text("[]", encoding="utf-8")
    button = OneShotButton()
    tts = FakeTTS()
    flow = VoiceStateMachine(ExplodingSpeech(), lambda record: True, button, MockLED(), tts, reminder)
    button.machine = flow
    thread = threading.Thread(target=flow.run)
    flow.attach_thread(thread)
    thread.start()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert flow.state is State.IDLE
    assert "出错了" in tts.spoken
