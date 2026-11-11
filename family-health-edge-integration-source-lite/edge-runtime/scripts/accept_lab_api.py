"""Manual lab smoke check against a running Android app, not an in-process server."""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import getpass
import http.client
import json
from pathlib import Path
import uuid

def verify(code: str) -> dict:
    token=None
    report={"environment":"ANDROID_EMULATOR_LAB","checks":{},"board_hardware_verified":False}
    def request(method,path,body=None,authorized=True):
        connection=http.client.HTTPConnection("127.0.0.1",18101,timeout=20)
        headers={"Content-Type":"application/json"}
        if authorized and token:headers["Authorization"]="Bearer "+token
        try:
            connection.request(method,path,None if body is None else json.dumps(body),headers)
            response=connection.getresponse();return response.status,json.loads(response.read())
        finally:connection.close()
    def check(name,condition):
        report["checks"][name]=bool(condition)
        if not condition:raise RuntimeError(name)
    try:
        check("public_health",request("GET","/v1/health",authorized=False)[0]==200)
        check("authorization_required",request("GET","/v1/members",authorized=False)[0]==401)
        status,result=request("POST","/v1/pairings/claim",{"code":code},authorized=False)
        check("pairing",status==201);token=result["data"]["token"]
        status,version=request("GET","/v1/version");check("lab_identity",status==200 and version["data"]["lab_mode"] is True)
        status,member=request("POST","/v1/members",{"name":"模拟器接口验收成员"});check("create_member",status==201)
        member_id=member["data"]["member_id"]
        status,pending=request("POST","/v1/lab/samples",{"metric":"heart_rate","value":72,"source_record_id":"manual-"+uuid.uuid4().hex})
        check("simulated_pending",status==202 and pending["data"]["simulated"] is True and pending["data"]["source"]=="lab_test_input")
        status,rows=request("GET",f"/v1/members/{member_id}/measurements")
        check("no_save_before_confirmation",status==200 and rows["data"]["items"]==[])
        status,saved=request("POST",f"/v1/pending-measurements/{pending['data']['pending_id']}/confirm",{"confirmed":True,"member_id":member_id})
        check("confirmed_save",status==201 and saved["data"]["simulated"] is True)
        status,rows=request("GET",f"/v1/members/{member_id}/measurements")
        check("database_query",status==200 and len(rows["data"]["items"])==1 and rows["data"]["items"][0]["source"]=="lab_test_input")
        status,result=request("GET",f"/v1/members/{member_id}/analysis")
        check("original_analysis",status==200 and result["data"]["member_id"]==member_id and result["data"]["simulated_input"] is True and bool(result["data"]["rule_version"]) and result["data"]["diagnosis"] is None)
        status,events=request("GET","/v1/events?after=0");check("event_replay",status==200 and any(e["member_id"]==member_id for e in events["data"]["items"]))
        check("revoke_session",request("DELETE","/v1/sessions/current")[0]==200)
        check("revoked_session_denied",request("GET","/v1/members")[0]==401);token=None
        report["status"]="PASS"
    except Exception as error:
        report["status"]="FAIL";report["error_type"]=type(error).__name__
    finally:
        if token:
            try:request("DELETE","/v1/sessions/current")
            except Exception:pass
    report["recorded_at"]=datetime.now(timezone.utc).isoformat()
    return report

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--output",type=Path,required=True);args=parser.parse_args()
    result=verify(getpass.getpass("Pairing code displayed on lab main screen: "))
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(result["status"],len(result["checks"]),"checks; no token or health values written")
    raise SystemExit(0 if result["status"]=="PASS" else 1)
