"""Read-only real-board API acceptance; pair with a code from the trusted board screen.

No health values, pairing codes or bearer tokens are written to the result file.
TLS certificate SHA-256 is checked BEFORE sending any authenticated request.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import http.client
import json
from pathlib import Path
import ssl
import time


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=18100)
    parser.add_argument("--pin", required=True, help="SHA-256 displayed on the trusted board screen")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    pin = args.pin.replace(":", "").lower()
    if len(pin) != 64 or any(c not in "0123456789abcdef" for c in pin):
        parser.error("--pin must be a 64-digit certificate SHA-256")
    # Self-signed device identity is authenticated by the mandatory out-of-band pin.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.minimum_version = ssl.TLSVersion.TLSv1_2

    def request(method: str, path: str, token: str | None = None, body: dict | None = None):
        connection = http.client.HTTPSConnection(args.host, args.port, timeout=10, context=context)
        try:
            connection.connect()
            actual = hashlib.sha256(connection.sock.getpeercert(binary_form=True)).hexdigest()
            if actual != pin:
                raise RuntimeError("TLS_PIN_MISMATCH")
            headers = {"Accept": "application/json"}
            if token is not None:
                headers["Authorization"] = "Bearer " + token
            payload = None
            if body is not None:
                payload = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
            connection.request(method, path, body=payload, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read(1024 * 1024))
        finally:
            connection.close()

    result = {"schema_version": "1.0.0", "started_at_unix": int(time.time()), "checks": {}, "real_board_required": True}
    token = None
    try:
        status, _ = request("GET", "/v1/health")
        result["checks"]["public_health"] = status == 200
        status, _ = request("GET", "/v1/members")
        result["checks"]["unauthenticated_denied"] = status == 401
        code = getpass.getpass("Board pairing code (hidden): ")
        status, claimed = request("POST", "/v1/pairings/claim", body={"code": code})
        if status != 201:
            raise RuntimeError("PAIRING_FAILED")
        token = claimed["data"]["token"]
        status, _ = request("POST", "/v1/pairings/claim", body={"code": code})
        result["checks"]["pairing_single_use"] = status == 401
        status, version = request("GET", "/v1/version", token)
        result["checks"]["version"] = status == 200 and version["data"]["contract_version"] == "1.2.0"
        status, data = request("GET", "/v1/members", token)
        members = data.get("data", {}).get("items", [])
        result["member_count"] = len(members)
        result["checks"]["members_available"] = status == 200 and bool(members)
        matched = 0
        analysis_ok = True
        for member in members:
            member_id = member["member_id"]
            status, measurements = request("GET", f"/v1/members/{member_id}/measurements?limit=10", token)
            items = measurements.get("data", {}).get("items", [])
            if status != 200:
                raise RuntimeError("MEASUREMENTS_QUERY_FAILED")
            status, summary = request("GET", f"/v1/members/{member_id}/summary", token)
            if status != 200:
                raise RuntimeError("SUMMARY_QUERY_FAILED")
            if items:
                latest = summary["data"]["latest"]
                if latest != items[0] or any(item["member_id"] != member_id or item["source"] != "yucheng_sdk" for item in items):
                    raise RuntimeError("RECORD_CONSISTENCY_FAILED")
                matched += 1
            status, analysis = request("GET", f"/v1/members/{member_id}/analysis", token)
            result_data = analysis.get("data", {})
            analysis_ok = analysis_ok and status == 200 and result_data.get("member_id") == member_id and bool(result_data.get("rule_version")) and result_data.get("diagnosis") is None and result_data.get("disease_probability") is None
        result["checks"]["original_analysis_available"] = analysis_ok and bool(members)
        result["checks"]["real_records_and_summary_consistent"] = matched > 0
        status, _ = request("GET", "/v1/events?after=0", token)
        result["checks"]["event_replay"] = status == 200
        status, _ = request("DELETE", "/v1/sessions/current", token)
        result["checks"]["session_revoked"] = status == 200
        status, _ = request("GET", "/v1/members", token)
        result["checks"]["revoked_token_denied"] = status == 401
        token = None
        result["status"] = "PASS" if all(result["checks"].values()) else "FAIL"
    except Exception as error:
        result["status"] = "FAIL"
        result["error_type"] = type(error).__name__
        # Omit exception text, which may include implementation or sensitive context.
    finally:
        if token is not None:
            try:
                request("DELETE", "/v1/sessions/current", token)
            except Exception:
                pass
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "passed_checks": sum(result["checks"].values()), "total_checks": len(result["checks"])}, ensure_ascii=False))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
