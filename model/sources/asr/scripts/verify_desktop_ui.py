"""Construct the Tk confirmation UI and test confirm/discard without persistent data."""

from __future__ import annotations

import json
import sys
import tkinter as tk
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop.app import DesktopApp


def final_event(text: str) -> dict[str, object]:
    return {"type": "final", "text_raw": text, "text_normalized": text}


def main() -> int:
    root = tk.Tk()
    root.withdraw()
    app = DesktopApp(root)
    app.emit(final_event("妈妈今天血压120/80，心率72"))
    app.drain_events()
    panel_visible = app.confirmation.winfo_manager() == "pack"
    editable_rows = len(app.measurement_vars)
    with patch("desktop.app.insert_record", return_value=[1, 2]) as insert:
        app.confirm_record()
        confirm_called = insert.call_count == 1

    app.emit(final_event("爸爸今天体温36.8度"))
    app.drain_events()
    app.discard_record()
    discard_cleared = app.active_record is None

    app.emit(final_event("今天天气不错"))
    app.drain_events()
    chat_has_no_panel = app.active_record is None
    root.destroy()
    report = {
        "passed": all(
            (panel_visible, editable_rows == 2, confirm_called, discard_cleared, chat_has_no_panel)
        ),
        "panel_visible_for_measurements": panel_visible,
        "editable_measurement_rows": editable_rows,
        "confirm_called_storage_once": confirm_called,
        "discard_cleared_without_storage": discard_cleared,
        "chat_has_no_panel": chat_has_no_panel,
        "real_database_written": False,
    }
    output = ROOT / "reports" / "desktop_ui_smoke.json"
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
