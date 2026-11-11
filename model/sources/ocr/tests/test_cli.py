from __future__ import annotations

from health_ocr.cli import ROOT, is_registered_synthetic


def test_only_manifest_registered_artifact_can_claim_synthetic_scope(tmp_path) -> None:
    assert is_registered_synthetic(ROOT / "data" / "synthetic" / "synthetic_clean.png")
    unregistered = tmp_path / "fake.png"
    unregistered.write_bytes(b"fake")
    assert is_registered_synthetic(unregistered) is False
