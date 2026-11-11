"""Add the implemented 2.1 routes to both board/lab contracts."""
from copy import deepcopy
import re

def extend(spec):
    schemas=spec['components']['schemas']
    def s(desc,**kw):return dict(type='string',description=desc,**kw)
    def b(desc,nullable=False):return dict(type='boolean',description=desc,**({'nullable':True} if nullable else {}))
    def obj(p,required=(),strict=False):return dict(type='object',properties=p,**({'required':list(required)} if required else {}),**({'additionalProperties':False} if strict else {}))
    def ref(name):return {'$ref':'#/components/schemas/'+name}
    def time(desc):return s(desc,format='date-time')
    schemas['PairingClaim']['properties'].update({'expires_at':time('访问 Token 到期时间，签发后 30 天'),'refresh_token':s('本客户端专用续期凭据；安全保存'),'refresh_expires_at':time('续期凭据到期时间，成功轮换后滚动 180 天')})
    schemas['SetupClaim']=deepcopy(schemas['PairingClaim']);schemas['SetupClaim']['properties']['claimed']=b('盒子已认领，固定为 true')
    schemas['SetupStatus']=obj({'terminal_id':s('盒子稳定设备 ID，切网后识别同一盒子'),'claimed':b('是否已被认领'),'api_version':s('接口版本，当前 2.1.0'),'setup_state':s('初始化状态',enum=['initializing','ap_ready','joining','lan_ready','unavailable']),'capabilities':obj({'wifi_scan':b('当前是否有 Wi-Fi 扫描权限和入口'),'wifi_configure':b('是否有系统/设备所有者级配网入口；实际连接结果以任务为准'),'ap_sta_concurrent':b('热点/STA 并发验证结果，未知为 null',True)})})
    schemas['WifiNetwork']=obj({'ssid':s('Wi-Fi 名称，隐藏网络可能为空'),'bssid':s('接入点 MAC 地址',nullable=True),'security':s('认证方式',enum=['open','wpa2_psk','wpa3_sae','wpa2_wpa3_transition','unsupported']),'signal_dbm':dict(type='integer',nullable=True,description='信号强度 dBm，通常为负数'),'connectable':b('认证方式可支持，不保证密码正确或硬件可用')})
    schemas['WifiScan']=obj({'scan_id':s('本次扫描任务 ID'),'status':s('任务状态',enum=['accepted','running','succeeded','failed']),'created_at':time('创建时间'),'finished_at':time('结束时间，未结束时省略'),'error_code':s('失败原因，仅失败时返回'),'networks':dict(type='array',items=ref('WifiNetwork'),description='本次新扫描结果，运行中或失败时可省略')})
    schemas['WifiConnectionRequest']=obj({'client_request_id':s('客户端生成并保存的请求 ID；同 ID 同参数重试不重复切网',minLength=16,maxLength=128,pattern='^[A-Za-z0-9_-]+$'),'ssid':s('目标网络名称，UTF-8 最多 32 字节',maxLength=32),'security':s('认证方式',enum=['open','wpa2_psk','wpa3_sae','wpa2_wpa3_transition']),'password':s('非开放网络必填，UTF-8 编码后 8–63 字节；开放网络不填',maxLength=63),'hidden':dict(type='boolean',default=False,description='是否为隐藏网络'),'bssid':s('可选指定无线接入点',pattern='^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$')},['client_request_id','ssid','security'],True)
    schemas['WifiConnection']=obj({'connection_id':s('连接任务 ID，切网后继续查询同一任务'),'client_request_id':s('提交时的客户端请求 ID'),'status':s('任务状态',enum=['accepted','connecting','succeeded','failed']),'target_ssid':s('本次目标网络名称'),'created_at':time('创建时间'),'finished_at':time('结束时间，未结束时省略'),'ap_may_disconnect':b('执行时热点可能断开，先保存凭据和任务 ID'),'error_code':s('失败原因，仅失败时返回'),'address':s('成功加入局域网后取得的 IPv4，可能随后变化'),'service_port':dict(type='integer',description='HTTPS/WSS 端口，18100')})
    schemas['DeviceConnection']=obj({'device_id':s('手表设备 ID'),'member_id':s('绑定的成员 ID，未绑定为 null',nullable=True),'state':s('该设备连接状态'),'auto_connect':b('是否自动重连目标'),'active_command_id':s('执行中的命令，无任务为 null',nullable=True),'last_sync_at':s('最近成功同步时间，未知为 null',nullable=True,format='date-time'),'last_error':s('该设备最近错误，未知为 null',nullable=True)})
    schemas['DeviceStatus']['properties']['collector'].setdefault('properties',{}).update({'connections':dict(type='array',items=ref('DeviceConnection'),description='逐设备状态，多人页面读取此数组'),'connected_count':dict(type='integer',description='当前已连接数')})
    schemas['Command']['properties'].update({'devices':dict(type='array',description='仅本次扫描命令发现的设备',items=obj({'device_id':s('设备 ID'),'name':s('扫描设备名称'),'rssi':dict(type='integer',nullable=True,description='信号强度 dBm'),'last_seen_at':time('本次最后发现时间'),'bound_member_id':s('扫描时绑定的成员 ID，未绑定为 null',nullable=True)})),'scan_completed_at':time('仅扫描命令：扫描结束时间')})
    header={'name':'Idempotency-Key','in':'header','required':True,'description':'客户端请求前生成并保存的至少 128 位随机值，建议 UUID；响应丢失原样重试，窗口 120 秒。','schema':dict(type='string',minLength=22,maxLength=128,pattern='^[A-Za-z0-9_-]+$')}
    def route(method,path,summary,output,body=None,code=200,public=False,key=False,description=''):
        params=[deepcopy(header)] if key else []
        params += [dict(name=name,**{'in':'path'},required=True,schema={'type':'string'}) for name in re.findall(r'{(.*?)}',path)]
        responses={str(code):{'description':'成功，业务结果位于 data','content':{'application/json':{'schema':obj({'status':s('响应状态',enum=['ok']),'request_id':s('请求追踪 ID'),'data':ref(output)})}}}}
        for error in [400,401,403,404,409,410,429,503]:responses[str(error)]={'description':{410:'任务结果过期',429:'认领尝试频繁',503:'缺系统权限、硬件不可用或服务尚未就绪'}.get(error,'请求失败，见 error.code'),'content':{'application/json':{'schema':ref('ApiError')}}}
        op=dict(summary=summary,operationId=method+'_'+re.sub('[^A-Za-z0-9]','_',path),tags=['无屏初始化' if '/setup/' in path else '认证'],description=description,responses=responses,parameters=params)
        if public:op['security']=[]
        if body is not None:op['requestBody']={'required':True,'content':{'application/json':{'schema':body}}}
        spec['paths'].setdefault(path,{})[method]=op
    codeBody=obj({'code':s('机身初始绑定码，与两分钟临时邀请配对码用途不同')},['code'],True)
    route('get','/v1/setup/status','无需登录查询初始化状态','SetupStatus',public=True)
    claimBody=obj({'code':s('机身固定配对码'),'client_name':s('旧客户端兼容字段，可省略')},['code'],True)
    route('post','/v1/setup/claim','用固定配对码登录盒子','SetupClaim',claimBody,201,True,True,'未认领时建立首个管理员。已认领时直接签发成员会话。相同 key 与 code 可在 120 秒内重取同次结果。')
    route('post','/v1/setup/wifi/scans','管理员请求一次 Wi-Fi 扫描','WifiScan',obj({},strict=True),202,description='扫描可能受权限或限流影响；60 秒内查询结果，不用旧缓存冒充新扫描。')
    route('get','/v1/setup/wifi/scans/{scan_id}','管理员查询本次 Wi-Fi 扫描','WifiScan')
    route('post','/v1/setup/wifi/connections','管理员提交家庭 Wi-Fi 连接任务','WifiConnection',ref('WifiConnectionRequest'),202,description='先发响应再切网。保存 connection_id，回到家庭网按 terminal_id 重新发现后查询。同请求 ID 不同参数返回 409；不同任务并发返回 NETWORK_BUSY。')
    route('get','/v1/setup/wifi/connections/{connection_id}','管理员查询 Wi-Fi 连接任务','WifiConnection',description='结果保存 24 小时。succeeded 表示盒子加入目标网络并取得地址，不代表外网可用或前端已重新发现。')
    route('post','/v1/sessions/refresh','自动续期并轮换客户端凭据','PairingClaim',obj({'refresh_token':s('当前客户端保存的续期凭据')},['refresh_token'],True),200,True,True,'不需要未过期的访问 Token。自动调用并原子保存新凭据；退出登录撤销本客户端整条会话链。')
    route('post','/v1/setup/recovery/claim','本机受控窗口内恢复管理员','SetupClaim',codeBody,201,True,True,'需受控 USB 工具先开启本机 5 分钟一次性窗口。标签 code 单独无效。保留家庭健康数据，撤销所有旧会话。')
    spec['info']['version']='2.1.0'
    spec['info']['description']+=' 无屏初始化和续期已接入；网络能力受系统权限限制；当前玉成适配器容量为 1，多表并发未交付。'
