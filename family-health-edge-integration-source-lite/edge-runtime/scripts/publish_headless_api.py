"""Publish a readable 2.1 reference, preserving the reviewed 2.0 baseline."""
from pathlib import Path
import html,json,re

ROOT=Path(__file__).resolve().parents[1]
spec=json.loads((ROOT/'configs/board_openapi.json').read_text(encoding='utf-8'))
schemas=spec['components']['schemas']
NAMES={'capabilities':'当前网络能力与权限','token':'访问令牌，放入 Authorization: Bearer 请求头','terminal_id':'盒子稳定设备 ID','identity':'账号身份与当前权限','account_id':'登录账号 ID','member_id':'关联的健康档案 ID','family_id':'家庭 ID','role':'角色：admin 管理员，member 普通成员','active':'账号是否有效','permissions':'权限集合','read_family_health':'是否可读全家健康数据','manage_family':'是否可管理家庭档案和权限'}
def resolved(schema):
    return resolved(schemas[schema['$ref'].split('/')[-1]]) if '$ref' in schema else schema
def rows(schema,prefix='data'):
    schema=resolved(schema);out=[]
    for key,raw in schema.get('properties',{}).items():
        item=resolved(raw);name=prefix+'.'+key;kind=item.get('type','object');desc=raw.get('description') or item.get('description') or NAMES.get(key)
        assert desc and re.search('[\u4e00-\u9fff]',desc),(name,desc)
        if item.get('nullable'):kind+=' / null'
        if 'enum' in item:desc+='；取值：'+', '.join(str(v) for v in item['enum'])
        out.append((name,kind,desc,key in schema.get('required',[])))
        if item.get('type')=='object':out.extend(rows(item,name))
        if item.get('type')=='array':out.extend(rows(item.get('items',{}),name+'[]'))
    return out

base=(ROOT/'docs/APP_TV_API_REFERENCE_2.0.md').read_text(encoding='utf-8')
base=base.replace('版本：2.0.0','版本：2.1.0').replace('更新时间：2026-11-02','更新时间：2026-11-05').replace('41 项板端 HTTP 接口 + 1 项 lab 接口','49 项板端 HTTP 接口 + 1 项 lab 接口').replace('当前为 2.0.0','当前为 2.1.0').replace('"contract_version": "2.0.0"','"contract_version": "2.1.0"')
base=base.replace('任务启动后该成员库中记录总数的增量','任务启动后该成员指定设备已保存记录数的增量').replace('刷新任务开始时该成员已保存记录总数','刷新任务开始时该成员指定设备已保存记录总数')
base=base.replace('| `data.token` | string | 兑换配对码后得到的访问令牌，放入 Authorization 请求头 |','| `data.token` | string | 兑换配对码后得到的访问令牌，放入 Authorization 请求头 |\n| `data.expires_at` | string | 访问令牌到期时间，签发后 30 天 |\n| `data.refresh_token` | string | 当前客户端专用的续期凭据，安全保存 |\n| `data.refresh_expires_at` | string | 续期凭据到期时间，成功轮换后滚动 180 天 |')
base=base.replace('collector 在 lab 中只有 sdk、state、simulated；其余字段由实际采集器状态决定。','collector 已补充 connections 和 connected_count；lab 无蓝牙，空数组不代表已连接手表。')
base=base.replace('"token": "example_token_not_valid",','"token": "example_token_not_valid",\n    "expires_at": "2026-12-05T08:00:00Z",\n    "refresh_token": "example_refresh_not_valid",\n    "refresh_expires_at": "2027-05-04T08:00:00Z",')
lines=['# 家庭健康板端 API 接口文档 2.1','',
       '路径继续使用 `/v1`。本版兼容原家庭接口，新增 8 项无屏/续期接口。正式 OpenAPI 为 `configs/board_openapi.json`，调试版为 `configs/board_lab_openapi.json`。',
       '', '首次登录需要用户操作；以后 APP/TV 自动在到期前调用续期接口并原子保存新凭据，无需反复输入配对码。30 天访问期、180 天滚动续期窗口不等于永久 Token。',
       '', '当前板端玉成 SDK 适配器容量为 1；逐设备状态接口已提供，多表并发仍受 SDK 限制。Wi-Fi 需要系统/设备所有者级能力，普通 APK 可明确返回不可用。','',
       '[跳转新增接口与设备字段](#headless-additions)','',base.split('\n',1)[1],
       '', '<a id="headless-additions"></a>','## 无屏与续期新增接口','',
       '成功使用统一 `status/request_id/data` 包装；错误使用 `status/request_id/error.code`。所有时间字段为 UTC ISO8601、带 Z，可带毫秒。',
       '', '认领、恢复和续期需要请求头 `Idempotency-Key`：客户端生成并保存至少 128 位随机值，建议 UUID；响应丢失时用原凭据和原 key 在 120 秒内重试。Body 不含 terminal_id。','']
new=[('/v1/setup/status','get'),('/v1/setup/claim','post'),('/v1/setup/wifi/scans','post'),('/v1/setup/wifi/scans/{scan_id}','get'),('/v1/setup/wifi/connections','post'),('/v1/setup/wifi/connections/{connection_id}','get'),('/v1/sessions/refresh','post'),('/v1/setup/recovery/claim','post')]
for index,(path,method) in enumerate(new,1):
    op=spec['paths'][path][method];public=op.get('security')==[]
    lines += [f'### N{index:02d}. {op["summary"]}','',f'`{method.upper()} {path}`','',
              '权限：'+('有效续期凭据' if path.endswith('/refresh') else '本机已打开的恢复窗口及机身 code' if '/recovery/' in path else '未认领盒子的机身 code' if path=='/v1/setup/claim' else '无需 Token' if public else '家庭管理员 Token')+'。','',op.get('description',''),'','**请求参数**','','| 参数 | 位置 | 类型 | 必填 | 中文含义 |','| --- | --- | --- | --- | --- |']
    for p in op.get('parameters',[]):lines.append(f'| `{p["name"]}` | {p["in"]} | string | 是 | {p.get("description","本次任务 ID")} |')
    request=op.get('requestBody',{}).get('content',{}).get('application/json',{}).get('schema')
    if request:
        for name,kind,desc,required in rows(request,'body'):lines.append(f'| `{name[5:]}` | Body | {kind} | {"是" if required else "否"} | {desc} |')
    if not op.get('parameters') and (request is None or not rows(request)):lines.append('| — | — | — | — | '+('Body 为空对象 {}' if method=='post' else '无参数')+' |')
    success=next((k,v) for k,v in op['responses'].items() if k.startswith('2'))
    data=success[1]['content']['application/json']['schema']['properties']['data']
    lines += ['',f'**返回字段（HTTP {success[0]}，均位于 data 内）**','','| 字段 | 类型 | 中文含义 |','| --- | --- | --- |']
    for name,kind,desc,_ in rows(data):lines.append(f'| `{name}` | {kind} | {desc} |')
    lines += ['']
lines += ['## 逐设备状态补充','','`GET /v1/devices/status` 新增以下字段；原单表字段继续保留，多目标时原单值字段为 null。','', '| 字段 | 类型 | 中文含义 |','| --- | --- | --- |', '| `data.collector.connected_count` | integer | 当前已连接设备数 |']
for name,kind,desc,_ in rows({'type':'object','properties':{'connections':{'type':'array','description':'逐设备状态数组','items':{'$ref':'#/components/schemas/DeviceConnection'}}}},'data.collector'):lines.append(f'| `{name}` | {kind} | {desc} |')
lines += ['', '`POST /v1/device-commands` 沿用 scan/connect/disconnect/sync。多人场景 sync/disconnect 必须传 device_id；有歧义返回 DEVICE_SELECTION_REQUIRED。当前适配器超过容量返回 CONNECTION_CAPACITY_REACHED。','',
          '扫描命令查询新增 devices 数组，包含 device_id、name、rssi、last_seen_at、bound_member_id；另返回 scan_completed_at。只表示该命令发现的设备，扫描结果 60 秒后返回 COMMAND_EXPIRED。','',
          '解绑/换绑停止目标设备的采集和自动重连，清理其未确认数据，保留已确认历史。已授权新读数自动入库；授权前历史和 pending 仍需确认。血糖/温度仍为 vendor_defined 原值，不能直接当作标准单位。','',
          'Wi-Fi 连接任务失败后尝试恢复旧网络或配置热点；连接结果保存 24 小时。Android 无法可靠备份的已有同名保存网络不覆盖其口令，返回 WIFI_SAVED_NETWORK_CONFLICT。开放网络无需 password，当前加密网络支持 8–63 字节口令，不支持企业认证。','',
          '退出 `DELETE /v1/sessions/current` 撤销本客户端整条访问/续期链。恢复管理员会撤销所有旧客户端会话；健康数据和家庭档案保留。','',
          '服务发现：DNS-SD 服务类型 `_family-health._tcp.`，端口从服务解析，当前 18100；TXT 只含 terminal_id、api_version，不广播 code、Token、密码或健康数据。首次发送秘密前按标签校验 TLS 指纹。']
document='\n'.join(lines)+'\n';out=ROOT/'docs/APP_TV_API_REFERENCE_2.1.md';out.write_text(document,encoding='utf-8')

def inline(text):
    text=html.escape(text).replace('&amp;#124;','&#124;')
    text=re.sub(r'`([^`]+)`',r'<code>\1</code>',text)
    text=re.sub(r'\*\*([^*]+)\*\*',r'<strong>\1</strong>',text)
    return re.sub(r'\[([^]]+)\]\((#[^)]+)\)',r'<a href="\2">\1</a>',text)
parts=[];i=0;source=document.splitlines()
while i<len(source):
    line=source[i]
    if line.startswith('```'):
        i+=1;block=[]
        while i<len(source) and not source[i].startswith('```'):block.append(source[i]);i+=1
        parts.append('<pre><code>'+html.escape('\n'.join(block))+'</code></pre>');i+=1;continue
    if line.startswith('|'):
        table=[]
        while i<len(source) and source[i].startswith('|'):table.append(source[i]);i+=1
        cells=lambda r:[c.strip() for c in r.strip().strip('|').split('|')]
        assert all(len(cells(r))==len(cells(table[0])) for r in table),table[:3]
        parts.append('<div class="scroll"><table><thead><tr>'+''.join('<th>'+inline(c)+'</th>' for c in cells(table[0]))+'</tr></thead><tbody>')
        for row in table[2:]:parts.append('<tr>'+''.join('<td>'+inline(c)+'</td>' for c in cells(row))+'</tr>')
        parts.append('</tbody></table></div>');continue
    if line.startswith('<a id='):parts.append(line)
    elif line.startswith('#'):
        n=len(line)-len(line.lstrip('#'));parts.append(f'<h{n}>'+inline(line[n:].strip())+f'</h{n}>')
    elif line.strip():parts.append('<p>'+inline(line)+'</p>')
    i+=1
page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>家庭健康 API 2.1</title><style>body{font:15px/1.7 system-ui,"Microsoft YaHei";margin:0;color:#243447;background:#f3f5f7}main{max-width:1200px;margin:24px auto;padding:32px;background:white}table{border-collapse:collapse;width:100%}th,td{border:1px solid #dce1e6;padding:10px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#eef3f8}.scroll{overflow:auto;margin:16px 0}pre{overflow:auto;padding:16px;background:#f6f8fa}h2{margin-top:48px}a{color:#185b9d}code{font:13px Consolas,monospace}p{overflow-wrap:anywhere}@media(max-width:700px){main{padding:16px}table{min-width:620px}}</style><main>'+''.join(parts)+'</main></html>'
(ROOT/'docs/APP_TV_API_REFERENCE_2.1.html').write_text(page,encoding='utf-8')
print(json.dumps({'new_routes':len(new),'known_new_fields_have_chinese_descriptions':True,'tables':page.count('<table>'),'markdown':str(out)},ensure_ascii=False))
