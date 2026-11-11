from __future__ import annotations

import json
from datetime import datetime

import numpy as np
import pytest

from tts.melo import TTS
from voicebox.confirm import match
from voicebox.reminder import ReminderScheduler, parse_reminders_json
from voicebox.state_machine import number_to_chinese


@pytest.mark.parametrize("text", ["对", "嗯", "可以", "行", "好的", "是的", "没错"])
def test_confirmation_keywords(text):
    assert match(text).action == "confirm"


@pytest.mark.parametrize("text", ["不对", "错", "错了", "重来", "不是"])
def test_denial_keywords(text):
    assert match(text).action == "deny"


def test_confirmation_timeout_and_unknown():
    assert match(None).action == "timeout"
    assert match("随便").action == "timeout"


def test_reminder_due_dedupe_weekday_and_reload(tmp_path):
    path = tmp_path / "reminders.json"
    path.write_text(
        json.dumps(
            [{"id": "rem_00000001", "time": "08:00", "member": "妈妈", "message": "吃药", "repeat": "daily"}],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    spoken = []
    scheduler = ReminderScheduler(path, spoken.append)
    now = datetime(2026, 8, 10, 8, 0)
    assert scheduler.tick(now) == ["rem_00000001"]
    assert scheduler.tick(now) == []
    assert spoken[0].member == "妈妈"


def test_once_reminder_does_not_replay_after_restart(tmp_path):
    path = tmp_path / "reminders.json"
    path.write_text(
        json.dumps(
            [{"id": "rem_00000002", "time": "08:00", "member": "爸爸", "message": "吃药", "repeat": "once"}],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    now = datetime(2026, 8, 10, 8, 0)
    assert ReminderScheduler(path, lambda item: None).tick(now) == ["rem_00000002"]
    tomorrow = datetime(2026, 8, 11, 8, 0)
    assert ReminderScheduler(path, lambda item: None).tick(tomorrow) == []


def test_invalid_reminder_rejected(tmp_path):
    path = tmp_path / "reminders.json"
    path.write_text('[{"id":"x","time":"99:00","member":"m","message":"x","repeat":"daily"}]', encoding="utf-8")
    with pytest.raises(ValueError):
        parse_reminders_json(path)


def test_tts_cache_and_playback_are_in_memory(tmp_path):
    synth_calls = []
    played = []

    def synth(text):
        synth_calls.append(text)
        return np.ones(4, dtype=np.float32), 16000

    tts = TTS(tmp_path, synthesize=synth, play=lambda samples, rate: played.append((samples.copy(), rate)))
    tts.precache(["已取消"])
    tts.speak("已取消")
    tts.speak("已取消")
    assert synth_calls == ["已取消"]
    assert len(played) == 2
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("value", "spoken"),
    [(0, "零"), (5.6, "五点六"), (10, "十"), (18, "十八"), (80, "八十"), (105, "一百零五"), (120, "一百二十")],
)
def test_tts_safe_chinese_numbers(value, spoken):
    assert number_to_chinese(value) == spoken
