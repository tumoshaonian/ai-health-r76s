"""Verify real lab HTTP in a fresh, disposable Android user; never print/save credentials."""
from datetime import datetime,timezone
from pathlib import Path
import argparse,http.client,json,subprocess,time,uuid
from accept_family_api import verify as verify_family

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--adb',required=True);p.add_argument('--serial',required=True);p.add_argument('--user',type=int,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    if args.user<=0:p.error('Only a disposable secondary Android user is allowed, never user 0')
    package='com.familyhealth.edge.terminal.lab';checks={};report={'scope':'ANDROID_EMULATOR_LAB_ISOLATED_USER','physical_board_verified':False}
    def adb(*arguments):return subprocess.run([args.adb,'-s',args.serial,*arguments],capture_output=True,check=True,timeout=120).stdout
    def call(method,path,body=None,token=None,key=None,expected=200):
        connection=http.client.HTTPConnection('127.0.0.1',18101,timeout=30);headers={'Content-Type':'application/json'}
        if token:headers['Authorization']='Bearer '+token
        if key:headers['Idempotency-Key']=key
        try:
            connection.request(method,path,None if body is None else json.dumps(body),headers);response=connection.getresponse();value=json.loads(response.read())
            if response.status!=expected:raise RuntimeError(f'{method} {path}: {response.status} '+value.get('error',{}).get('code','UNEXPECTED'))
            return value.get('data',value.get('error'))
        finally:connection.close()
    def check(name,condition):checks[name]=bool(condition);assert condition,name
    def credential_body(value):return {'refresh_token':value['refresh_token']}
    try:
        for _ in range(60):
            try:status=call('GET','/v1/setup/status');break
            except (OSError,RuntimeError):time.sleep(1)
        else:raise RuntimeError('Lab API unavailable')
        check('fresh_box_unclaimed',not status['claimed'])
        check('public_status_has_no_secrets',not any(k in status for k in ['code','password','ssid','token','members']))
        adb('shell','am','broadcast','--user',str(args.user),'-n',package+'/com.familyhealth.edge.terminal.BoardSetupReceiver','-a','com.familyhealth.edge.FACTORY_EXPORT')
        for _ in range(30):
            try:factory=json.loads(adb('exec-out','run-as',package,'--user',str(args.user),'cat','files/factory-label.json'));break
            except (subprocess.CalledProcessError,ValueError):time.sleep(1)
        else:raise RuntimeError('Controlled USB export failed')
        adb('shell','run-as',package,'--user',str(args.user),'rm','files/factory-label.json')
        check('factory_id_and_pin',factory['terminal_id']==status['terminal_id'] and len(factory['certificate_sha256'])==64)
        body={'code':factory['code']};key=str(uuid.uuid4());first=call('POST','/v1/setup/claim',body,key=key,expected=201)
        check('first_claim_admin',first['identity']['role']=='admin')
        check('claim_retry_same_result',first==call('POST','/v1/setup/claim',body,key=key,expected=201))
        joined=call('POST','/v1/setup/claim',body,key=str(uuid.uuid4()),expected=201)
        check('existing_family_direct_member_pairing',joined['identity']['role']=='member' and bool(joined['token']))
        check('claim_key_required',call('POST','/v1/setup/claim',body,expected=400)['code']=='IDEMPOTENCY_KEY_REQUIRED')
        check('no_terminal_id_request',call('POST','/v1/setup/claim',{**body,'terminal_id':status['terminal_id']},key=str(uuid.uuid4()),expected=400)['code']=='FIELD_NOT_ALLOWED')
        check('claimed_persisted',call('GET','/v1/setup/status')['claimed'])
        seconds=lambda field:(datetime.fromisoformat(first[field])-datetime.now(timezone.utc)).total_seconds()
        check('utc_token_expiry',first['expires_at'].endswith('Z') and 29*86400<seconds('expires_at')<=30*86400)
        check('rolling_refresh_window',first['refresh_expires_at'].endswith('Z') and 179*86400<seconds('refresh_expires_at')<=180*86400)
        admin=first['token'];version=call('GET','/v1/version',token=admin);check('contract_2_1',version['contract_version']=='2.1.0')
        pairing=call('POST','/v1/pairings',{'role':'member'},admin,expected=201);member=call('POST','/v1/pairings/claim',{'code':pairing['code']},expected=201)
        check('ordinary_invite_renewable',member['identity']['role']=='member' and bool(member['refresh_token']))
        for suffix in ['scans','connections']:
            path='/v1/setup/wifi/'+suffix
            check('wifi_'+suffix+'_anonymous_denied',call('POST',path,{},expected=401)['code']=='AUTH_REQUIRED')
            check('wifi_'+suffix+'_ordinary_denied',call('POST',path,{},member['token'],expected=403)['code']=='ADMIN_REQUIRED')
            check('wifi_'+suffix+'_lab_explicitly_unavailable',call('POST',path,{},admin,expected=503)['code']=='WIFI_CONFIGURATION_UNAVAILABLE')
        check('recovery_needs_local_window',call('POST','/v1/setup/recovery/claim',body,key=str(uuid.uuid4()),expected=409)['code']=='RECOVERY_WINDOW_REQUIRED')
        refresh_key=str(uuid.uuid4());next_credentials=call('POST','/v1/sessions/refresh',credential_body(first),token='expired-access-token',key=refresh_key)
        check('refresh_needs_no_valid_access',next_credentials['identity']['role']=='admin')
        check('refresh_retry_same_result',next_credentials==call('POST','/v1/sessions/refresh',credential_body(first),key=refresh_key))
        check('old_refresh_other_key_rejected',call('POST','/v1/sessions/refresh',credential_body(first),key=str(uuid.uuid4()),expected=401)['code']=='REFRESH_INVALID')
        fixture=call('POST','/v1/members',{'name':'无屏恢复验收（模拟）'},admin,expected=201)['member_id']
        pending=call('POST','/v1/lab/samples',{'metric':'heart_rate','value':72,'source_record_id':'headless-'+uuid.uuid4().hex},admin,expected=202)
        record=call('POST','/v1/pending-measurements/'+pending['pending_id']+'/confirm',{'confirmed':True,'member_id':fixture},admin,expected=201)
        call('DELETE','/v1/sessions/current',token=admin)
        check('logout_revokes_new_access',call('GET','/v1/me',token=next_credentials['token'],expected=401)['code']=='AUTH_REQUIRED')
        check('logout_revokes_refresh',call('POST','/v1/sessions/refresh',credential_body(next_credentials),key=str(uuid.uuid4()),expected=401)['code']=='REFRESH_INVALID')
        check('logout_does_not_revoke_other_client',call('GET','/v1/me',token=member['token'])['role']=='member')
        adb('shell','am','broadcast','--user',str(args.user),'-n',package+'/com.familyhealth.edge.terminal.BoardSetupReceiver','-a','com.familyhealth.edge.OPEN_RECOVERY')
        time.sleep(1);recovery_key=str(uuid.uuid4());recovered=call('POST','/v1/setup/recovery/claim',body,key=recovery_key,expected=201)
        check('usb_controlled_recovery',recovered['identity']['role']=='admin')
        check('recovery_retry_same_result',recovered==call('POST','/v1/setup/recovery/claim',body,key=recovery_key,expected=201))
        check('recovery_revokes_other_old_client',call('GET','/v1/me',token=member['token'],expected=401)['code']=='AUTH_REQUIRED')
        check('recovery_keeps_profile',call('GET','/v1/members/'+fixture,token=recovered['token'])['name']=='无屏恢复验收（模拟）')
        records=call('GET','/v1/members/'+fixture+'/measurements',token=recovered['token'])['items']
        check('recovery_keeps_health_records',len(records)==1 and records[0]['record_id']==record['record_id'])
        family=verify_family(recovered['token']);report['family_regression']=family;check('family_http_regression',family['status']=='PASS')
        report['status']='PASS'
    except Exception as error:report['status']='FAIL';report['error_type']=type(error).__name__;report['error']=str(error)
    report['checks']=checks;report['recorded_at']=datetime.now(timezone.utc).isoformat();args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(report['status'],len(checks),'headless checks;',len(report.get('family_regression',{}).get('checks',{})),'family checks; credentials not printed/saved')
    if report['status']!='PASS':print(report.get('error_type'),report.get('error'));raise SystemExit(1)

if __name__=='__main__':main()
