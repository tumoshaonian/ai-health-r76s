"""Record existing host/build evidence; never substitutes for running device tests."""
from __future__ import annotations

import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "acceptance/unified-board-20261031"


def digest(path: Path) -> dict:
    return {"path": path.relative_to(ROOT).as_posix(), "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def main() -> None:
    core = []
    for path in sorted((ROOT / "android_app/build/board-core/test-results/test").glob("TEST-*.xml")):
        suite = ET.parse(path).getroot()
        core.append({"suite": suite.attrib["name"], "timestamp": suite.attrib["timestamp"],
                     **{k: int(suite.attrib[k]) for k in ("tests", "failures", "errors", "skipped")},
                     "cases": [case.attrib["name"] for case in suite.findall("testcase")]})
    assert len(core) == 5 and sum(x["tests"] for x in core) == 25
    assert all(x["failures"] == x["errors"] == x["skipped"] == 0 for x in core)
    raw_events = [json.loads(line) for line in (OUT / "flutter-tests.jsonl").read_text().splitlines() if line.strip()]
    # Flutter may interleave daemon process-start notifications with test-runner events.
    assert all(isinstance(e,dict) or (isinstance(e,list) and all(x.get("event")=="test.startedProcess" for x in e)) for e in raw_events)
    events = [e for e in raw_events if isinstance(e,dict)]
    cases = {e["test"]["id"]: e["test"]["name"] for e in events if e["type"] == "testStart"
             and not e["test"]["name"].startswith("loading ") and e["test"]["name"] not in ("(setUpAll)", "(tearDownAll)")}
    finished = {e["testID"]: e for e in events if e["type"] == "testDone"}
    assert len(cases) == 21 and all(finished[k]["result"] == "success" and not finished[k]["skipped"] for k in cases)
    assert events[-1]["type"] == "done" and events[-1]["success"] is True
    assert "No issues found!" in (OUT / "flutter-analysis.txt").read_text()
    assert "BUILD SUCCESSFUL" in (OUT / "build.txt").read_text()
    signature = (OUT / "apk-signature.txt").read_text()
    assert "Verified using v2 scheme (APK Signature Scheme v2): true" in signature
    assert "CN=Android Debug" in signature
    apk = ROOT / "android_app/build/app/outputs/apk/debug/app-debug.apk"
    test_apk = ROOT / "android_app/build/app/outputs/apk/androidTest/debug/app-debug-androidTest.apk"
    with zipfile.ZipFile(apk) as archive:
        models=json.loads((ROOT / "android_app/assets/asr_candidate.json").read_text())["model"]
        for name,info in models["files"].items():
            data=archive.read("assets/flutter_assets/"+models["asset_prefix"]+"/"+name)
            assert len(data)==info["bytes"] and hashlib.sha256(data).hexdigest()==info["sha256"]
        assert "assets/flutter_assets/assets/health_rules.json" in archive.namelist()
        abis = sorted({p.split("/")[1] for p in archive.namelist() if p.startswith("lib/") and p.endswith(".so")})
        assert abis == ["arm64-v8a"]
    manifest = ET.parse(ROOT / "android_app/build/app/intermediates/merged_manifests/debug/processDebugManifest/AndroidManifest.xml").getroot()
    ns = "{http://schemas.android.com/apk/res/android}"
    app = manifest.find("application")
    assert manifest.attrib["package"] == "com.familyhealth.edge.terminal"
    assert app.attrib[ns + "allowBackup"] == app.attrib[ns + "usesCleartextTraffic"] == "false"
    service = next(s for s in app.findall("service") if s.attrib[ns + "name"].endswith(".BoardService"))
    assert service.attrib[ns + "exported"] == "false" and service.attrib[ns + "foregroundServiceType"] == "connectedDevice"
    permissions = sorted(p.attrib[ns + "name"] for p in manifest.findall("uses-permission"))
    assert not {"android.permission.SCHEDULE_EXACT_ALARM", "android.permission.WRITE_EXTERNAL_STORAGE", "android.permission.READ_EXTERNAL_STORAGE"}.intersection(permissions)
    spec = json.loads((ROOT / "configs/board_openapi.json").read_text(encoding="utf-8-sig"))
    methods = sum(method in ("get", "post", "put", "patch", "delete", "options", "head") for path in spec["paths"].values() for method in path)
    assert len(spec["paths"]) == 20 and methods == 24
    lock = json.loads((ROOT / "configs/board_dependency_lock.json").read_text(encoding="utf-8-sig"))
    for entry in lock["files"]:
        path = ROOT.parents[2] / entry["path"]
        assert path.stat().st_size == entry["bytes"] and hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
    assert len(lock["files"]) == 11
    sbom = json.loads((ROOT / "configs/board_sbom.cdx.json").read_text())
    assert sbom["bomFormat"] == "CycloneDX" and len(sbom["components"]) >= 22
    ast.parse((ROOT / "scripts/accept_board_api.py").read_text(encoding="utf-8"))
    source = set()
    for folder in ("android_app/board-core/src", "android_app/android/app/src", "android_app/lib", "android_app/test"):
        source.update(p for p in (ROOT / folder).rglob("*") if p.is_file())
    for pattern in ("configs/board_*.json", "android_app/board-core/*.kts"):
        source.update(ROOT.glob(pattern))
    source.update(ROOT / path for path in ("android_app/build-board.ps1", "android_app/pubspec.yaml", "android_app/pubspec.lock", "android_app/android/app/build.gradle.kts", "android_app/android/app/src/main/AndroidManifest.xml", "android_app/android/settings.gradle.kts", "android_app/android/build.gradle.kts", "android_app/android/gradle.properties", "android_app/android/gradle/wrapper/gradle-wrapper.properties", "scripts/accept_board_api.py", "scripts/record_board_acceptance.py", "scripts/board_sbom.init.gradle"))
    delivered = []
    for path in (apk, test_apk):
        target = OUT / ("family-health-unified-debug.apk" if path == apk else "family-health-unified-debug-androidTest.apk")
        shutil.copy2(path, target)
        delivered.append(digest(target))
        assert delivered[-1]["sha256"] == digest(path)["sha256"]
    report = {
        "schema_version": "1.0.0", "recorded_at": datetime.now(timezone.utc).isoformat(),
        "scope": "UNIFIED_FLUTTER_BOARD_ENGINEERING_CANDIDATE", "contract_version": "1.2.0",
        "artifacts": [digest(apk), digest(test_apk)],
        "delivered_artifacts": delivered,
        "application_id": manifest.attrib["package"], "native_abis": abis,
        "android_min_sdk": 26, "android_target_sdk": 35,
        "debug_signature_v2_verified": True, "permissions": permissions,
        "unified_flutter_build": {"success": True, "evidence": "build.txt"},
        "core_junit": {"tests": 25, "failures": 0, "errors": 0, "skipped": 0, "suites": core,
                       "environment": "Host JVM; real SQLite JDBC and TLS/WSS sockets, not Android execution"},
        "flutter_tests": {"tests": 21, "failures": 0, "cases": list(cases.values()), "evidence": "flutter-tests.jsonl"},
        "flutter_analysis": {"issues": 0, "evidence": "flutter-analysis.txt"},
        "original_flutter_host_full_apk": {"verified": True, "entry": "android_app", "standalone_host_retired": True},
        "openapi": {"paths": len(spec["paths"]), "operations": methods},
        "vendor_artifacts_hash_verified": len(lock["files"]),
        "engineering_runtime_sbom": {"path": "configs/board_sbom.cdx.json", "components": len(sbom["components"]), "license_review_complete": False},
        "device_tests": {"built": 3, "executed": 0},
        "user_verified_original_sdk_demo": True, "candidate_executed_on_board": False,
        "phone_app_modified_or_integrated_this_round": False, "tv_modified_or_integrated_this_round": False,
        "not_accepted": ["new APK BLE callbacks", "Android SQLite and Keystore execution", "board LAN HTTPS/WSS", "restart/reconnect", "24h stability", "service-owned Dart isolate execution on Android", "real-device field semantics", "AI score/report/alerts"],
        "product_release_allowed": False,
        "evidence": [digest(OUT / name) for name in ("build.txt", "apk-signature.txt", "flutter-tests.jsonl", "flutter-analysis.txt")],
        "source_files": [digest(path) for path in sorted(source)],
        "analysis": {"implementation": "android_app/lib/health_rules.dart", "adapter": "android_app/lib/board_analysis.dart", "runtime": "service-owned Dart isolate", "android_execution_verified": False},
    }
    (OUT / "verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"core_tests": 25, "flutter_tests": 21, "analysis_issues": 0, "device_tests_executed": 0, "artifacts": report["artifacts"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
