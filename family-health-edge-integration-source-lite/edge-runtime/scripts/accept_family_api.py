"""Exercise the running Android lab application using only its public family API.

Creates explicitly simulated acceptance members/readings/reports. Tokens stay in memory
and are revoked. Existing member profiles, roles, readings and thresholds are not edited.
"""
from datetime import datetime,timedelta,timezone
import argparse,getpass,http.client,json,uuid
from pathlib import Path
from urllib.parse import urlencode

class Client:
    def __init__(self,token=None):self.token=token
    def call(self,method,path,body=None,expected=200):
        connection=http.client.HTTPConnection('127.0.0.1',18101,timeout=30)
        headers={'Content-Type':'application/json'}
        if self.token:headers['Authorization']='Bearer '+self.token
        try:
            connection.request(method,path,None if body is None else json.dumps(body),headers)
            response=connection.getresponse();result=json.loads(response.read())
            if expected is None:return response.status,result
            if response.status!=expected:raise RuntimeError(f'{method} {path}: {response.status} '+result.get('error',{}).get('code','UNKNOWN'))
            return result['data']
        finally:connection.close()
    def close(self):
        if self.token:self.call('DELETE','/v1/sessions/current');self.token=None

def verify(admin_token):
    admin=Client(admin_token);peers=[];report={'environment':'ANDROID_EMULATOR_LAB','checks':{},'physical_board_verified':False}
    def check(name,condition):
        report['checks'][name]=bool(condition)
        if not condition:raise RuntimeError(name)
    def invite(member=None,role='member'):
        body={'role':role}
        if member:body['member_id']=member
        pairing=admin.call('POST','/v1/pairings',body,201)
        peer=Client();result=peer.call('POST','/v1/pairings/claim',{'code':pairing['code']},201)
        peer.token=result['token'];peers.append(peer);return peer
    try:
        check('public_health',Client().call('GET','/v1/health')['status']=='ok_engineering')
        check('auth_required',Client().call('GET','/v1/members',expected=None)[0]==401)
        version=admin.call('GET','/v1/version');check('contract_2_1_lab',version['contract_version']=='2.1.0' and version['lab_mode'] is True)
        me=admin.call('GET','/v1/me');family=admin.call('GET','/v1/family');check('household_identity',me['family_id']==family['family_id'] and me['role']=='admin')
        events=admin.call('GET','/v1/events?after=0');after=events['next_sequence']
        while events['items']:
            events=admin.call('GET',f'/v1/events?after={after}');after=events['next_sequence']
        original_ids={m['member_id'] for m in admin.call('GET','/v1/members')['items']}
        member=admin.call('POST','/v1/members',{'name':'接口2.0验收成员（模拟）','relation':'其他','gender':'男','age':64,'height_cm':170,'weight_kg':65,'medical_history':'模拟录入，仅供接口验收'},201)['member_id'];report['fixture_member_id']=member
        profile=admin.call('PATCH',f'/v1/members/{member}',{'age':65})
        check('full_profile_partial_patch',profile['age']==65 and profile['relation']=='其他' and profile['gender']=='男' and profile['height_cm']==170)
        history=admin.call('GET',f'/v1/members/{member}/medical-history')['items'];check('history_summary_same_source',len(history)==1)
        entry=admin.call('POST',f'/v1/members/{member}/medical-history',{'name':'模拟病史条目','category':'chronic','note':'测试数据'},201)
        admin.call('PATCH',f"/v1/members/{member}/medical-history/{entry['id']}",{'note':'已修改的模拟备注'})
        check('history_crud',len(admin.call('GET',f'/v1/members/{member}/medical-history')['items'])==2)
        viewer=invite(member)
        check('ordinary_role',viewer.call('GET','/v1/me')['role']=='member')
        check('whole_family_read',original_ids.issubset({m['member_id'] for m in viewer.call('GET','/v1/members')['items']}))
        check('profile_write_denied',viewer.call('PATCH',f'/v1/members/{member}',{'name':'越权改名'},expected=None)[0]==403)
        check('role_write_denied',viewer.call('PATCH',f'/v1/members/{member}/role',{'role':'admin'},expected=None)[0]==403)
        check('invite_denied',viewer.call('POST','/v1/pairings',{},expected=None)[0]==403)
        admin.call('PATCH',f'/v1/members/{member}/role',{'role':'admin'})
        check('promotion_existing_token',viewer.call('GET','/v1/me')['role']=='admin')
        check('multiple_administrators',admin.call('GET','/v1/family')['administrator_count']>=2)
        admin.call('PATCH',f'/v1/members/{member}/role',{'role':'member'})
        check('demotion_existing_token',viewer.call('PATCH',f'/v1/members/{member}',{'name':'越权改名'},expected=None)[0]==403)
        check('operator_unchanged',admin.call('GET','/v1/me')['role']=='admin')
        threshold=admin.call('PATCH',f'/v1/members/{member}/thresholds',{'confirmed':True,'metrics':{'heart_rate':{'min':50,'max':90}}})
        check('threshold_confirmed',threshold['metrics']['heart_rate']['max']==90)
        check('threshold_write_denied',viewer.call('PATCH',f'/v1/members/{member}/thresholds',{'confirmed':True,'metrics':{}},expected=None)[0]==403)
        now=datetime.now(timezone.utc).replace(microsecond=0)
        # This predates lab-watch binding history. Explicit confirmation assigns these
        # simulated historical readings without changing an existing device owner.
        for index,(metric,value) in enumerate([('heart_rate',100),('blood_oxygen',98),('systolic_blood_pressure',120),('diastolic_blood_pressure',78),('steps',6000)]):
            at=(now-timedelta(days=3,minutes=index)).isoformat().replace('+00:00','Z')
            pending=admin.call('POST','/v1/lab/samples',{'metric':metric,'value':value,'measured_at':at,'source_record_id':'family-api-'+uuid.uuid4().hex},202)
            check('pending_simulated_'+metric,pending['requires_confirmation'] is True and pending['simulated'] is True)
            check('admin_confirmation_'+metric,admin.call('POST',f"/v1/pending-measurements/{pending['pending_id']}/confirm",{'confirmed':True,'member_id':member},201)['member_id']==member)
        all_rows=viewer.call('GET',f'/v1/members/{member}/measurements')
        check('complete_health_query',len(all_rows['items'])==5 and all(r['simulated'] is True for r in all_rows['items']))
        check('oxygen_filter',len(viewer.call('GET',f'/v1/members/{member}/measurements?metric=blood_oxygen')['items'])==1)
        ids=set();cursor=None
        while True:
            query={'limit':2}
            if cursor:query['cursor']=cursor
            page=viewer.call('GET',f'/v1/members/{member}/measurements?'+urlencode(query))
            for row in page['items']:
                check('page_unique_'+row['metric'],row['record_id'] not in ids);ids.add(row['record_id'])
            cursor=page['next_cursor']
            if not cursor:break
        check('pagination_complete',len(ids)==5)
        check('bad_cursor_rejected',viewer.call('GET',f'/v1/members/{member}/measurements?cursor=1',expected=None)[0]==400)
        for suffix in ['summary','trends','analysis']:
            check('retired_'+suffix,admin.call('GET',f'/v1/members/{member}/{suffix}',expected=None)[0]==404)
        created=viewer.call('POST',f'/v1/members/{member}/reports',{'type':'weekly'},201)
        report_id=created['report_id'];report['fixture_report_id']=report_id
        check('original_rule_report',bool(created['analysis']['rule_version']) and created['analysis']['attention_level']=='ATTENTION' and created['data_quality']['simulated_input'] is True and created['overall_score'] is None)
        check('report_and_suggestions_one_source',len(created['suggestions'])>=1 and created['status']=='complete')
        viewer.call('POST',f'/v1/members/{member}/reports',{'type':'weekly'},201)
        check('report_history',len(viewer.call('GET',f'/v1/members/{member}/reports')['items'])==2)
        check('report_type_filter',viewer.call('GET',f'/v1/members/{member}/reports?type=monthly')['items']==[])
        admin.call('PATCH',f'/v1/members/{member}',{'name':'接口2.0验收成员（改名验证）'})
        check('immutable_report',viewer.call('GET',f'/v1/reports/{report_id}')['profile']['name']=='接口2.0验收成员（模拟）')
        admin.call('PATCH',f'/v1/members/{member}',{'name':'接口2.0验收成员（模拟）'})
        alerts=viewer.call('GET',f'/v1/alerts?member_id={member}&status=active')['items'];check('rule_alert_deduplicated',len(alerts)==1)
        alert_id=alerts[0]['alert_id'];handled=viewer.call('POST',f'/v1/alerts/{alert_id}/action',{'action':'ignore'})
        check('alert_action_actor',handled['status']=='ignored' and bool(handled['acted_by']))
        check('alert_state_shared',admin.call('GET',f'/v1/alerts?member_id={member}&status=active')['items']==[])
        status=viewer.call('GET','/v1/devices/status');check('real_android_status',status['terminal']['database_ok'] is True and status['terminal']['service_running'] is True and status['collector']['simulated'] is True)
        device=next(d for d in admin.call('GET','/v1/devices')['items'] if d['device_id']=='lab-watch')
        temporary_binding=device['member_id'] is None
        if temporary_binding:admin.call('POST','/v1/devices/lab-watch/binding',{'member_id':member})
        try:
            target=member if temporary_binding else device['member_id']
            code,result=viewer.call('POST',f'/v1/members/{target}/refresh',{},expected=None)
            check('lab_refresh_never_fakes_ble',code==409 and result['error']['code']=='LAB_HAS_NO_BLUETOOTH')
        finally:
            if temporary_binding:admin.call('DELETE','/v1/devices/lab-watch/binding')
        changes=viewer.call('GET',f'/v1/events?after={after}')['items'];check('events_include_reports_and_alerts',any(e['type']=='report.created' for e in changes) and any(e['type']=='alert.updated' for e in changes))
        archive=admin.call('POST','/v1/members',{'name':'待归档的接口验收成员（模拟）'},201)['member_id'];archived_peer=invite(archive)
        admin.call('DELETE',f'/v1/members/{archive}')
        check('archived_account_disabled',archived_peer.call('GET','/v1/members',expected=None)[0]==401);archived_peer.token=None
        check('existing_members_retained',original_ids.issubset({m['member_id'] for m in admin.call('GET','/v1/members')['items']}))
        report['status']='PASS'
    except Exception as error:
        report['status']='FAIL';report['error_type']=type(error).__name__;report['error']=str(error)
    finally:
        for peer in peers:
            try:peer.close()
            except Exception:pass
        try:admin.close();report['temporary_sessions_revoked']=True
        except Exception:report['temporary_sessions_revoked']=False
    report['recorded_at']=datetime.now(timezone.utc).isoformat()
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    client=Client();pairing=client.call('POST','/v1/pairings/claim',{'code':getpass.getpass('Admin pairing code from lab screen: ')},201)
    result=verify(pairing['token']);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(result['status'],len(result['checks']),'checks; tokens were not printed or saved')
    if result['status']!='PASS':print(result.get('error_type'),result.get('error'))
    raise SystemExit(0 if result['status']=='PASS' else 1)
