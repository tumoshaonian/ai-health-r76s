"""Generate the board/lab OpenAPI artifacts from the household contract 2.0 catalog."""
from copy import deepcopy
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def ref(name):return {'$ref':'#/components/schemas/'+name}
def obj(properties,required=(),strict=False):
    return {'type':'object','properties':properties,**({'required':list(required)} if required else {}),**({'additionalProperties':False} if strict else {})}
def array(items):return {'type':'array','items':items}
def string(**kwargs):return {'type':'string',**kwargs}
def nullable(schema):return {**schema,'nullable':True}
def page(schema):return obj({'items':array(schema),'next_cursor':nullable(string(description='下一页原样回传；null 表示没有下一页。首次查询不发送 cursor。'))},['items','next_cursor'])
def envelope(schema):return obj({'status':string(enum=['ok']),'request_id':string(),'data':schema},['status','request_id','data'])
METRICS=['heart_rate','steps','distance','calories','deep_sleep_seconds','light_sleep_seconds','rem_sleep_seconds','systolic_blood_pressure','diastolic_blood_pressure','blood_oxygen','respiration_rate','hrv','blood_glucose_vendor','temperature_integer','temperature_fraction','sdk_record']
PROFILE={'name':string(maxLength=64,minLength=1),'relation':nullable(string(maxLength=256)),'gender':nullable(string(maxLength=256)),'age':nullable({'type':'integer','minimum':0,'maximum':130}),'birth_date':nullable(string(format='date')),'medical_history':nullable(string(maxLength=8000,description='成员病史的文字摘要，与 medical-history 条目同源。设置此字段更新摘要条目；清空只移除摘要条目，不删除其他病史。')),'height_cm':nullable({'type':'number','minimum':0,'maximum':300}),'weight_kg':nullable({'type':'number','minimum':0,'maximum':1000}),'blood_type':nullable(string()),'phone':nullable(string()),'wechat':nullable(string()),'email':nullable(string())}
SCHEMAS={
 'ApiError':obj({'status':string(enum=['error']),'request_id':string(),'error':obj({'code':string()},['code'])},['status','request_id','error']),
 'Member':obj({**PROFILE,'id':string(),'member_id':string(),'family_id':string(),'role':string(enum=['admin','member']),'has_device':{'type':'boolean'},'updated_at':string(format='date-time')},['member_id','id','name','family_id','role']),
 'MemberCreate':obj(PROFILE,['name'],True),'MemberPatch':obj(PROFILE,strict=True),
 'RolePatch':obj({'role':string(enum=['admin','member'])},['role'],True),
 'Identity':obj({'account_id':string(),'member_id':nullable(string()),'family_id':string(),'role':string(enum=['admin','member']),'active':{'type':'boolean'},'permissions':obj({'read_family_health':{'type':'boolean'},'manage_family':{'type':'boolean'}})},['account_id','family_id','role']),
 'Family':obj({'family_id':string(),'terminal_id':string(),'member_count':{'type':'integer'},'administrator_count':{'type':'integer'},'ordinary_member_can_view':string(enum=['whole_family'])}),
 'Pairing':obj({'code':string(pattern='^[0-9]{8}$'),'expires_at':string(format='date-time'),'terminal_id':string(),'role':string(enum=['admin','member']),'member_id':nullable(string())}),
 'PairingClaim':obj({'token':string(description='复制此字段原文到 Apifox Auth 的 Bearer Token 输入框；不要加 {{}}、引号或 Bearer 前缀。'),'terminal_id':string(),'identity':ref('Identity')},['token','identity']),
 'HistoryEntry':obj({'id':string(),'member_id':string(),'name':string(),'category':nullable(string()),'diagnosed_at':nullable(string(format='date')),'note':nullable(string()),'source':string(),'summary_text':string(),'updated_at':string(format='date-time')}),
 'HistoryCreate':obj({'name':string(maxLength=256),'category':nullable(string(maxLength=256)),'diagnosed_at':nullable(string(format='date')),'note':nullable(string(maxLength=4000))},['name'],True),
 'HistoryPatch':obj({'name':string(maxLength=256),'category':nullable(string(maxLength=256)),'diagnosed_at':nullable(string(format='date')),'note':nullable(string(maxLength=4000))},strict=True),
 'Measurement':obj({'record_id':string(),'member_id':string(),'device_id':string(),'metric':string(enum=METRICS),'value':nullable({'type':'number'}),'unit':string(description='无法核实厂家单位时为 vendor_defined，不做假换算。'),'measured_at':string(format='date-time'),'received_at':string(format='date-time'),'period_start':string(format='date-time'),'source':string(enum=['yucheng_sdk','lab_test_input']),'simulated':{'type':'boolean'},'confirmed':{'type':'boolean'},'record_kind':string(enum=['measurement','sdk_record']),'source_kind':string(),'sdk_payload':{'type':'object','additionalProperties':True,'description':'该健康记录的 SDK 扩展字段原样保留。'},'sdk_payloads':{'type':'object','additionalProperties':{'type':'object'},'description':'相同读数从不同 SDK 回调类型收到时，按类型保留全部字段。'},'time_source':string(),'source_record_id':string(),'quality':string()},['record_id','member_id','metric','value','unit','measured_at','confirmed']),
 'MeasurementsPage':{**page(ref('Measurement')),'properties':{**page(ref('Measurement'))['properties'],'member_id':string(),'family_id':string(),'data_source':string(enum=['local_confirmed_history'])}},
 'PendingMeasurement':obj({'pending_id':string(),'device_id':string(),'metric':string(enum=METRICS),'value':nullable({'type':'number'}),'unit':string(),'measured_at':string(format='date-time'),'requires_confirmation':{'type':'boolean'},'source':string(),'simulated':{'type':'boolean'},'sdk_payload':{'type':'object'},'sdk_payloads':{'type':'object'}}),
 'Thresholds':obj({'member_id':string(),'version':{'type':'integer'},'metrics':{'type':'object','additionalProperties':obj({'min':{'type':'number'},'max':{'type':'number'},'unit':string()})},'updated_by':string(),'updated_at':string(format='date-time')}),
 'ThresholdPatch':obj({'confirmed':{'type':'boolean','enum':[True]},'version':{'type':'integer'},'metrics':{'type':'object','additionalProperties':nullable(obj({'min':{'type':'number','minimum':0},'max':{'type':'number','minimum':0},'unit':string()},strict=True))}},['confirmed','metrics'],True),
 'Refresh':obj({'refresh_id':string(),'family_id':string(),'member_id':string(),'device_id':string(),'command_id':string(),'status':string(enum=['accepted','running','succeeded','requires_confirmation','failed']),'created_at':string(format='date-time'),'finished_at':string(format='date-time'),'saved_count':{'type':'integer'},'pending_count':{'type':'integer'},'error_code':nullable(string()),'failed_history_types':array(string()),'source':string(enum=['board_sdk'])},['refresh_id','member_id','status']),
 'ReportRequest':obj({'type':string(enum=['basic','weekly','special','comparison','monthly'],default='weekly'),'from':string(format='date-time'),'to':string(format='date-time')},strict=True),
 'Report':obj({'report_id':string(),'family_id':string(),'member_id':string(),'type':string(),'status':string(enum=['complete']),'generated_at':string(format='date-time'),'generated_by':string(),'from':string(format='date-time'),'to':string(format='date-time'),'snapshot_sha256':string(),'profile':ref('Member'),'medical_history':array(ref('HistoryEntry')),'thresholds':ref('Thresholds'),'analysis':{'type':'object','additionalProperties':True,'description':'原 Dart 引擎结果，含规则版本、指标分析和关注级别；不生成诊断或疾病概率。'},'suggestions':array(obj({'metric':string(),'text':string(),'basis':array({'type':'object'})})),'data_quality':obj({'record_count':{'type':'integer'},'profile_context_used':{'type':'boolean'},'medical_history_used':{'type':'boolean'},'all_inputs_confirmed':{'type':'boolean'},'simulated_input':{'type':'boolean'}}),'record_ids':array(string()),'overall_score':nullable({'type':'number'}),'limitations':array(string())},['report_id','member_id','status','analysis','suggestions','data_quality']),
 'Alert':obj({'alert_id':string(),'member_id':string(),'family_id':string(),'member_name':string(),'metric':string(),'value':{'type':'number'},'unit':string(),'measured_at':string(format='date-time'),'level':string(enum=['ATTENTION','OBSERVE']),'status':string(enum=['unread','read','ignored']),'created_at':string(format='date-time'),'message':string(),'report_id':string(),'trigger':{'type':'object'},'acted_by':string(),'acted_at':string(format='date-time')}),
 'Device':obj({'device_id':string(),'name':string(),'sdk_name':string(),'type':string(),'simulated':{'type':'boolean'},'battery_level':nullable({'type':'integer'}),'member_id':nullable(string()),'capture_authorized':{'type':'boolean'}}),
 'DeviceStatus':obj({'family_id':string(),'collector':{'type':'object','additionalProperties':True,'description':'玉成 SDK 实际连接、命令和历史类型状态；lab 明确标记模拟器。'},'terminal':obj({'service_running':{'type':'boolean'},'network_connected':{'type':'boolean'},'ip':nullable(string()),'storage_total_bytes':{'type':'integer'},'storage_used_bytes':{'type':'integer'},'database_size_bytes':{'type':'integer'},'database_ok':{'type':'boolean'},'app_version':string(),'android_version':string(),'firmware_build':string(),'lab_mode':{'type':'boolean'},'updated_at':string(format='date-time')}),'devices':array(ref('Device'))}),
 'Command':obj({'command_id':string(),'type':string(enum=['scan','connect','disconnect','sync']),'device_id':nullable(string()),'status':string(enum=['accepted','running','succeeded','failed']),'created_at':string(format='date-time'),'finished_at':string(format='date-time'),'error_code':nullable(string()),'failed_history_types':array(string())}),
}
PATHS={}
SCHEMAS['Refresh']['properties']['read_finished_at']=string(format='date-time',description='SDK 读取完成时间；待确认时尚不是最终入库完成。')
def parameter(name,location,schema,description='',required=False):return {'name':name,'in':location,'required':required,'description':description,'schema':schema}
def query(name,schema,description=''):return parameter(name,'query',schema,description)
PAGING=[query('limit',{'type':'integer','minimum':1,'maximum':200,'default':100}),query('cursor',string(),'首次查询不勾选；后续只填响应 next_cursor，不能填页码 1。')]
def route(method,path,summary,tag,schema=None,body=None,code=200,parameters=(),public=False,deprecated=False,description=''):
    responses={str(code):{'description':'成功，响应 JSON 的 data 为业务结果。','content':{'application/json':{'schema':envelope(schema or {'type':'object'})}}}}
    for status,message in [(400,'参数格式或游标错误'),(401,'Token 无效或配对码已使用/过期'),(403,'需要家庭管理员权限'),(404,'成员/资源不存在'),(409,'SDK 忙、断连、归属冲突、最后管理员或无确认数据'),(413,'数据范围过大'),(422,'没有支持的分析指标或原引擎拒绝输入'),(503,'SDK/分析引擎未就绪或执行失败')]:responses[str(status)]={'description':message,'content':{'application/json':{'schema':ref('ApiError')}}}
    op={'summary':summary,'operationId':method+'_'+path.replace('/','_').replace('{','').replace('}','').replace('-','_'),'tags':[tag],'responses':responses}
    if description:op['description']=description
    op['parameters']=[parameter(name,'path',string(),'请从相关接口响应复制真实 ID。',True) for name in __import__('re').findall(r'\{([^}]+)\}',path)]+list(parameters)
    if public:op['security']=[]
    if deprecated:op['deprecated']=True
    if body:op['requestBody']={'required':True,'content':{'application/json':{'schema':body}}}
    PATHS.setdefault(path,{})[method]=op

route('get','/v1/health','检查接口服务存活（不代表 SDK 已连接）','基础',public=True)
route('get','/v1/version','契约版本、数据库版本和指标目录','基础')
route('get','/v1/family','当前家庭及管理员数量','家庭',ref('Family'))
route('get','/v1/me','当前账号、对应成员和实时权限','家庭',ref('Identity'))
route('get','/v1/accounts','管理员查询家庭登录账号','家庭',obj({'items':array(ref('Identity'))}))
route('patch','/v1/accounts/{account_id}/role','管理员修改账号角色，至少保留一名管理员','家庭',ref('Identity'),ref('RolePatch'))
route('post','/v1/pairings','管理员签发一次性家庭配对码，默认普通成员','认证',ref('Pairing'),obj({'role':string(enum=['member','admin'],default='member'),'member_id':string()},strict=True),201,description='绑定已有 member_id 时按该档案兑换当时的角色登录，邀请不修改角色；管理员通过成员 role 接口明确授予权限。未指定成员时创建独立账号。签发人被撤销管理员权限，未兑换邀请立即失效。板端可信管理页可用于首次管理员设置。')
route('post','/v1/pairings/claim','兑换配对码获取 Token；配对码两分钟、一次有效','认证',ref('PairingClaim'),obj({'code':string(pattern='^[0-9]{8}$')},['code'],True),201,public=True)
route('delete','/v1/sessions/current','退出登录并撤销当前 Token','认证')
route('get','/v1/members','查询当前家庭全部有效成员','成员',obj({'items':array(ref('Member'))}))
route('post','/v1/members','管理员添加完整家庭成员档案','成员',ref('Member'),ref('MemberCreate'),201)
route('get','/v1/members/{member_id}','获取成员完整档案','成员',ref('Member'))
route('patch','/v1/members/{member_id}','管理员局部更新档案，未传字段不覆盖','成员',ref('Member'),ref('MemberPatch'))
route('delete','/v1/members/{member_id}','移出有效成员列表、停止采集和账号访问，保留历史记录','成员')
route('patch','/v1/members/{member_id}/role','管理员设置/取消成员管理员角色，人数不限','成员',ref('Member'),ref('RolePatch'))
route('get','/v1/members/{member_id}/medical-history','查询成员病史条目（与档案摘要同源）','成员',obj({'items':array(ref('HistoryEntry'))}))
route('post','/v1/members/{member_id}/medical-history','管理员添加用户录入病史','成员',ref('HistoryEntry'),ref('HistoryCreate'),201)
route('patch','/v1/members/{member_id}/medical-history/{entry_id}','管理员修改病史条目','成员',ref('HistoryEntry'),ref('HistoryPatch'))
route('delete','/v1/members/{member_id}/medical-history/{entry_id}','管理员删除病史条目','成员')
route('get','/v1/members/{member_id}/measurements','查询完整已确认健康数据和 SDK 扩展字段','健康数据',ref('MeasurementsPage'),parameters=[*PAGING,query('metric',string(enum=METRICS),'不勾选则查询全部指标。'),query('from',string(format='date-time'),'包含起点，首次可不勾选。'),query('to',string(format='date-time'),'包含终点，首次可不勾选。')],description='该 GET 读取板端历史数据库。需要从手表取新数据时先 POST refresh，等待其结束/确认保存后再调用本接口。sdk_record 的 value=null，完整 SDK 数据在 sdk_payload/sdk_payloads 中。')
route('post','/v1/members/{member_id}/refresh','请求板端调用玉成 SDK 刷新手表数据','健康数据',ref('Refresh'),obj({'device_id':string()},strict=True),202,description='同成员/设备并发刷新合并；202 只是接受。串行读取 10 类已接入历史命令，单类超时 45 秒，最长约 465 秒。不支持、断开、部分失败会显式返回。lab 没有真实蓝牙，不伪造成功。')
route('get','/v1/refreshes/{refresh_id}','查询 SDK 刷新结果及已保存/待确认数量','健康数据',ref('Refresh'))
route('post','/v1/members/{member_id}/reports','板端使用原 Dart 规则生成并保存统一报告与建议','报告',ref('Report'),ref('ReportRequest'),201,description='未指定范围时 weekly/basic/special/comparison 为最近 7 天，monthly 最近 30 天；最大 366 天/10000 条已确认记录。档案、病史和阈值保存快照。当前原规则不使用年龄/病史为分析因子，不返回虚构评分。失败不生成假报告。')
route('get','/v1/members/{member_id}/reports','查询报告历史或某类型最新报告','报告',page(ref('Report')),parameters=[*PAGING,query('type',string(enum=['basic','weekly','special','comparison','monthly'])),query('latest',{'type':'boolean','default':False}),query('from',string(format='date-time'),'报告生成时间起点'),query('to',string(format='date-time'),'报告生成时间终点')])
route('get','/v1/reports/{report_id}','读取固定报告快照，查询不重新分析','报告',ref('Report'))
route('get','/v1/alerts','查询报告规则产生的家庭预警和历史处理状态','预警',page(ref('Alert')),parameters=[*PAGING,query('member_id',string()),query('status',string(enum=['all','active','unread','read','ignored'],default='all')),query('level',string(enum=['ATTENTION','OBSERVE']))],description='原规则在报告生成时产生关注项；缺失/过期输入不伪造生理预警。active 指尚未处理的 unread；处理状态家庭共享。')
route('post','/v1/alerts/{alert_id}/action','标记预警已读/忽略，记录处理账号并同步各端','预警',ref('Alert'),obj({'action':string(enum=['read','ignore'])},['action'],True))
route('get','/v1/members/{member_id}/thresholds','查询成员已确认阈值，默认未配置','设置',ref('Thresholds'))
route('patch','/v1/members/{member_id}/thresholds','管理员确认修改阈值；不接受未知单位指标','设置',ref('Thresholds'),ref('ThresholdPatch'))
route('post','/v1/members/{member_id}/thresholds/reset','管理员确认恢复未配置默认状态','设置',ref('Thresholds'),obj({'confirmed':{'type':'boolean','enum':[True]},'version':{'type':'integer'}},['confirmed'],True))
route('get','/v1/devices','管理员查询设备、成员绑定及采集授权','设备',obj({'items':array(ref('Device'))}))
route('get','/v1/devices/status','查询真实终端状态、SDK 连接及设备列表','设备',ref('DeviceStatus'))
route('patch','/v1/devices/{device_id}','管理员重命名设备，SDK 重发现不会覆盖名称','设备',ref('Device'),obj({'name':string(maxLength=64,minLength=1)},['name'],True))
route('post','/v1/devices/{device_id}/binding','管理员将手表绑定到家庭成员','设备',body=obj({'member_id':string()},['member_id'],True))
route('delete','/v1/devices/{device_id}/binding','管理员解绑，停止新增授权保存，保留历史','设备')
route('post','/v1/devices/{device_id}/capture-authorization','管理员明确授权/撤销新读数持续保存','设备',body=obj({'confirmed':{'type':'boolean'}},['confirmed'],True))
route('post','/v1/device-commands','管理员发起真实 SDK 扫描/连接/断开/同步','设备',ref('Command'),obj({'type':string(enum=['scan','connect','disconnect','sync']),'device_id':string()},['type'],True),202)
route('get','/v1/device-commands/{command_id}','查询设备命令执行结果（进程内最近 100 条）','设备',ref('Command'))
route('get','/v1/pending-measurements','管理员查询尚未确认的 SDK 记录','采集确认',obj({'items':array(ref('PendingMeasurement'))}))
route('post','/v1/pending-measurements/{pending_id}/confirm','管理员明确确认记录归属并入库','采集确认',ref('Measurement'),obj({'confirmed':{'type':'boolean','enum':[True]},'member_id':string()},['confirmed'],True),201)
route('get','/v1/events','游标补查变化事件，支持同路径 WSS 升级','事件',obj({'items':array({'type':'object'}),'next_sequence':{'type':'integer'}}),parameters=[query('after',{'type':'integer','minimum':0,'default':0})])

def main():
    spec={'openapi':'3.0.3','info':{'title':'家庭健康 Android 板端接口','version':'2.0.0','description':'板端独占玉成 SDK；家庭范围共享健康数据；多管理员；完整 SDK 查询；统一原 Dart 报告/建议。工程候选，不代表 R76S/手表真机通过。'},'servers':[{'url':'https://{board_host}:18100','variables':{'board_host':{'default':'192.168.1.100'}}}],'security':[{'bearerAuth':[]}],'paths':PATHS,'components':{'securitySchemes':{'bearerAuth':{'type':'http','scheme':'bearer','description':'只填配对返回的 data.token 原文，不加 {{}}。'}},'schemas':SCHEMAS}}
    for is_lab in [False,True]:
        artifact=deepcopy(spec)
        if is_lab:
            artifact['info']['title']+=' · 模拟器验收'
            artifact['servers']=[{'url':'http://127.0.0.1:18101','description':'仅 Android 模拟器回环，经 adb forward 到电脑；不用于真实板端部署。'}]
            artifact['paths']['/v1/lab/samples']={'post':{'summary':'仅 lab：提交明确标记的模拟读数，仍需确认','operationId':'post_lab_samples','tags':['调试专用'],'requestBody':{'required':True,'content':{'application/json':{'schema':obj({'metric':string(enum=[m for m in METRICS if m!='sdk_record']),'value':{'type':'number'},'source_record_id':string(pattern='^[A-Za-z0-9._-]{1,100}$'),'measured_at':string(format='date-time')},['metric','value','source_record_id'],True)}}},'responses':{'202':{'description':'模拟输入已接受，返回待确认记录或已有记录。','content':{'application/json':{'schema':envelope(ref('PendingMeasurement'))}}},'403':{'description':'管理员权限必需','content':{'application/json':{'schema':ref('ApiError')}}}}}}
        target=ROOT/('configs/board_lab_openapi.json' if is_lab else 'configs/board_openapi.json')
        from headless_openapi import extend
        extend(artifact)
        target.write_text(json.dumps(artifact,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        operations=sum(m in ('get','post','patch','delete') for p in artifact['paths'].values() for m in p)
        print(target.name,len(artifact['paths']),'paths',operations,'operations')
if __name__=='__main__':main()
