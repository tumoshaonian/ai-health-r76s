from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_frontend_avoids_high_risk_dom_and_code_sinks() -> None:
    script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    forbidden = [
        ".innerHTML",
        ".outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
        "localStorage",
        "sessionStorage",
        "postMessage(",
    ]
    for token in forbidden:
        assert token not in script


def test_frontend_has_no_inline_script_or_event_handlers() -> None:
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "<script src=\"/app.js\" defer></script>" in html
    assert "onclick=" not in html
    assert "onload=" not in html
    assert "<script>" not in html
    assert "https://" not in html


def test_frontend_exposes_only_engineering_health_model_handoff() -> None:
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    assert 'id="handoff"' in html
    assert "不会自动写入正式健康数据库" in html
    assert "/prepare-health-model-input" in script
    assert "尚未写入正式健康数据库" in script
