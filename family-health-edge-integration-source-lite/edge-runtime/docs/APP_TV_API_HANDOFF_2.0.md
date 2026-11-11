# 家庭健康终端：APP / TV 接口接入文档

交接日期：2026-11-02 ｜ 接口契约：2.0.0 ｜ 对应板端应用：2.0.0-family-candidate+4

本文给手机 APP 和 TV 开发使用，可脱离原仓库阅读。同包的 `board_openapi.json` 是板端 HTTP 定义，`board_lab_openapi.json` 是模拟器定义，可直接导入 Apifox。两者来自同一业务实现；lab 仅额外提供模拟数据接口。接口契约版本是 2.0.0，但实际 URL **仍以 `/v1/` 开头，不要改为 `/v2/`**。

## 1. 接入范围与职责

完整链路：手表 → 板端玉成 SDK → 归属确认/明确持续授权 → 板端本地数据库 → APP / TV。

- 板端唯一连接手表，负责 SDK 采集、数据库、原健康分析、报告存档及接口服务。APP / TV 不连接同一块手表，不维护另一套采集或报告计算逻辑。
- 一块板端对应一个家庭。普通家庭账号和管理员均可读取全家健康数据；仅管理员修改档案、病史、角色、阈值、设备及采集授权/确认。
- 普通账号可以请求刷新、生成报告、读取报告和处理家庭预警。管理员数量不限，至少保留一名管理员。
- `account_id` 是登录身份；可选 `member_id` 是健康档案；两者不能混用。无登录账号的家人也能有健康档案，无绑定健康档案的账号也能登录。
- 不提供短信/密码登录、云端账号或互联网远程访问；本次使用家庭终端配对登录。客户端服务地址需要配置，不能写死板端 IP。

## 2. 连接地址与网络

### 实际板端

HTTP API 基址：`https://<板端局域网IP>:18100`。

事件连接：`wss://<板端局域网IP>:18100/v1/events?after=<sequence>`。

APP / TV 与板端在可互通的局域网中；若跨网段或有无线客户端隔离，需先解决网络可达性。当前没有自动发现接口，请提供终端地址配置入口。

板端使用终端自有证书。首次配对时，从可信板端管理页取得 **证书 SHA-256 指纹**（证书 DER 内容的 SHA-256，64 位十六进制）和终端 ID，与客户端连接的证书绑定校验；之后 HTTP 和 WSS 都使用该信任关系。不是在首次连接时无条件接受任意自签证书，也不是关闭全局证书校验。证书变化时需要重新核对/配对，不应静默放行。配对码不等于证书指纹。

### 模拟器提前联调

在板端模拟器运行 lab 主程序，点击「启动接口服务（无需手表）」。在该工程 `android_app` 目录执行 `./connect-apifox.ps1` 后，**这台电脑上的 Apifox** 使用 `http://127.0.0.1:18101`。

手机/TV 中的 `127.0.0.1` 指向手机/TV 自身，不能用它访问开发电脑。运行在同一开发电脑上的标准 Android 模拟器通常通过 `http://10.0.2.2:18101` 访问电脑；需先验证 `/v1/health`，且仅调试构建允许 HTTP。其他电脑、实体手机和实体 TV 不能直接复用本机回环转发地址：可各自在本机运行 lab，或由联调负责人提供明确可达的测试入口。当前脚本只建立本机端口转发，不包含局域网代理。

更换/重启模拟器、ADB 或电脑后，端口转发可能丢失，需重新执行脚本。`ECONNREFUSED` 表示尚未连到 HTTP 服务，应检查服务与转发，不是 Token 错误。换到实际板端后切换为 HTTPS 地址及对应证书；模拟器和板端数据库不会自动同步。

完成登录后可 `GET /v1/version` 检查 data.contract_version、database_schema_version、terminal_id、lab_mode、measurement_metrics 和 product_complete。当前契约 2.0.0、数据库 schema 2；lab_mode 表示是否为调试变体，product_complete=false 表示尚未完成正式产品验收，不代表接口服务不可用。

## 3. 通用请求与响应

请求和响应均使用 UTF-8 JSON。除 `GET /v1/health`、`POST /v1/pairings/claim` 外，HTTP 接口均需：

```http
Authorization: Bearer <data.token原文>
Content-Type: application/json
```

Token 输入不加引号、不写 `{{实际Token}}`，不要重复添加 Authorization 请求头。GET 不携带 Body；需要空 Body 的操作发送 `{}`。当前传输层接收 HTTP/1.1，JSON Body 上限 65536 字节，不支持 chunked 请求体；客户端应序列化 JSON 并发送 Content-Length。

成功包装示例（健康检查，200）：

```json
{"status":"ok","request_id":"示例请求ID","data":{"status":"ok_engineering","product_complete":false}}
```

错误包装示例（401）：

```json
{"status":"error","request_id":"示例请求ID","error":{"code":"AUTH_REQUIRED"}}
```

客户端统一拆出 `data`，不要把包装层直接当业务对象。用 HTTP 状态和 `error.code` 处理错误，记录 request_id 便于联调；不得在日志中输出 Token 或整批个人健康数据。创建通常返回 201，异步受理返回 202，不能只接受 200。空查询是 `items: []`，不是失败；可空值/缺失字段不能强转为 0、正常或健康满分。

ID 均为不透明字符串：从上一个响应读取，不要预设 `member_id=1`。时间采用 ISO8601，例如 `2026-11-02T08:00:00Z`；展示时转换为本地时区，查询参数通过标准 URL 编码。

## 4. 首次配对、身份和权限

1. 可信板端管理页生成管理员配对码。选定成员时该本地操作明确授予对应档案管理员身份；未选成员时使用终端本地管理员身份。远端没有免登录生成首个管理员的接口。
2. APP / TV 调用 `POST /v1/pairings/claim`，Body `{"code":"<屏幕上的八位数字>"}`。保留前导零，code 是字符串。
3. 成功 201，取 `data.token`、`data.terminal_id`、`data.identity`；Token 按系统安全存储能力保存。一次配对码只兑换一次，不要让 APP 和 TV 共用同一个待兑换码。
4. `GET /v1/me` 获取当前 account_id、可选 member_id、role、family_id 和 permissions；`GET /v1/family` 获取家庭及管理员数量；`GET /v1/members` 取成员列表。
5. Token 有效期 30 天；两分钟限制只针对配对码。没有 refresh-token 接口，过期后重新配对。`DELETE /v1/sessions/current` 撤销当前 Token。

配对码有效两分钟、一次使用；同一终端当前只有一份有效码，生成新码会替换旧码，尝试次数也有限。板端进程重启会丢失未兑换的配对码。兑换结果不确定时，不要无限重试已使用的码，重新生成即可。

已有管理员通过 `POST /v1/pairings` 邀请其他客户端：

```json
{"member_id":"<已有成员ID>"}
```

指定成员时，只绑定该档案，角色按兑换当时的档案决定。若要设置管理员，先明确调用 `PATCH /v1/members/{member_id}/role`，Body `{"role":"admin"}`；不能靠邀请 Body 恢复旧权限。不指定成员时，`{"role":"member"}` 或 `{"role":"admin"}` 创建独立账号，不共用终端本地账号。签发人被降级/归档后，未兑换邀请失效。

管理员可 `GET /v1/accounts` 查询登录账号，`PATCH /v1/accounts/{account_id}/role` 修改角色。绑定档案账号的角色与该档案一致。每次请求从数据库读取权限，同一个 Token 降级后立即失去写权限；客户端收到 403 应刷新 `/me` 并更新页面权限，不要把首次登录的 role 永久缓存。最后管理员降级/归档会返回 `LAST_ADMIN_REQUIRED`。

## 5. 家庭成员档案和病史

成员列表 `GET /v1/members` → `data.items`；详情 `GET /v1/members/{member_id}`。`id` 是 member_id 的兼容别名，建议统一使用 member_id。

管理员添加 `POST /v1/members`：

```json
{"name":"测试家人","relation":"父亲","gender":"男","age":65,"medical_history":"用户自行填写的病史"}
```

可选字段还包括 birth_date、height_cm、weight_kg、blood_type、phone、wechat、email。姓名必填且最多 64 字；age 是 0–130 的整数；身高单位 cm、体重单位 kg。当前 relation/gender 是字符串，没有强制固定枚举，APP/TV 需要约定一致的发送值，不要自作数值编码。

修改 `PATCH /v1/members/{member_id}` 只发送变更字段，如 `{"name":"新姓名","age":66}`，省略字段不覆盖；可选字段可传 null。已有非空 birth_date 时，年龄按生日和板端当前日期计算，不能同时把 age 当作独立固定值。

病史摘要 medical_history 与条目同源。`GET/POST /v1/members/{member_id}/medical-history` 查询/添加条目；`PATCH/DELETE /v1/members/{member_id}/medical-history/{entry_id}` 修改/删除。新增示例：

```json
{"name":"用户填写的病史名称","category":"chronic","diagnosed_at":"2020-01-01","note":"用户填写的备注"}
```

category 当前是自由字符串，name 必填最多 256 字，note 最多 4000 字；diagnosed_at 是可选日期。通过档案更新摘要只更新摘要条目，清空摘要不删除另外添加的条目。

`DELETE /v1/members/{member_id}` 为归档：移出有效成员、停止绑定/授权并禁用其档案关联账号，底层历史保留。归档成员的常规详情/健康/报告查询不再可用；当前没有归档恢复/回收站查询接口，不要将其设计成可立即撤销的操作。

## 6. 健康数据与 SDK 刷新

### 查询历史

`GET /v1/members/{member_id}/measurements` 返回 `data.items`、`next_cursor`、member_id、family_id、data_source。GET 读取本地已确认数据，不会每次请求都连接手表。

可选 query：metric、from、to、limit、cursor。from/to 包含起止边界；limit 为 1–200，默认 100。首次不传 cursor；下一页原样传上次 next_cursor，为 null 时结束；cursor 不是页码，不能填 1，也不要跨成员/筛选条件复用。

记录包含 record_id、member_id、device_id、metric、value、unit、measured_at、period_start、received_at、source_record_id、source、simulated、confirmed、time_source、quality，以及可选 SDK 原始扩展 sdk_payload、按回调类型合并的 sdk_payloads。并非每条记录都会出现全部可选字段。

- 已映射指标：heart_rate、steps、distance、calories、deep_sleep_seconds、light_sleep_seconds、rem_sleep_seconds、systolic_blood_pressure、diastolic_blood_pressure、blood_oxygen、respiration_rate、hrv、blood_glucose_vendor、temperature_integer、temperature_fraction。
- 未映射记录使用 metric=sdk_record、value=null，完整数据见 SDK 扩展。客户端应能保留/忽略不认识的指标或新增扩展字段，不能因其存在导致整页解析失败。
- 心率 bpm、血压 mmHg、血氧 %、呼吸 breaths/min、睡眠时长 s；其他未知厂家单位可能为 vendor_defined。不得擅自把距离、热量、血糖或温度整数/小数部分当成标准健康值换算。
- SDK 时间不可信时保留 received_at 等来源/质量标识，不要将接收时间当作已核实的测量时间；simulated=true 的数据应标为模拟。

APP/TV 自行从完整记录中选择展示字段；板端不提供某个页面专属的卡片 DTO。当前没有单独的曲线桶聚合接口，需要图表时按指标和时间范围取记录再做展示分组，不要在端上重做健康风险分析。

### 主动刷新手表

1. 先查看 `GET /v1/devices/status`。管理员负责扫描、连接和绑定到成员；普通账号不能代替管理员确认归属。
2. 调用 `POST /v1/members/{member_id}/refresh`，Body `{}`；该成员有多设备时传 `{"device_id":"<设备ID>"}`。
3. 202 返回 refresh_id、command_id、status。受理不等于已保存；同成员/同设备的进行中刷新可合并。
4. 轮询 `GET /v1/refreshes/{refresh_id}`。建议页面可取消轮询或退到后台，不用一个 HTTP 请求等待数分钟。刷新串行读取十类 SDK 历史，单类超时 45 秒，总等待可能约 465 秒。
5. accepted/running：继续等；requires_confirmation：提示需要管理员确认；succeeded：重新查询 measurements；failed：显示 error_code，并允许查看已保存部分数据，不能当作全部同步成功。

进度提供 saved_count、pending_count、failed_history_types、read_finished_at 和 finished_at 等字段。saved_count 是任务开始后该成员库中记录数量的增量，不等于 SDK 回调总条数；重读去重可能为 0。read_finished_at 仅指 SDK 读取结束，待确认时仍未最终完成。

管理员通过 `GET /v1/pending-measurements` 查询待确认项，再 `POST /v1/pending-measurements/{pending_id}/confirm`，Body `{"confirmed":true,"member_id":"<实际归属成员ID>"}`。待确认记录仅内存保留（15 分钟、最多 1000 条），进程退出会丢失；确认超时/丢弃可令刷新失败为 CONFIRMATION_NOT_COMPLETED，不能忽略此状态。

已绑定且具备管理员明确持续授权的新读数可按时间归属自动保存；授权之前的历史仍需明确确认。不能为方便联调默认自动给所有手表授权。SDK 支持类型、字段和单位仍需实际手表核验。

## 7. 统一报告、建议和预警

生成：`POST /v1/members/{member_id}/reports`，Body `{}` 或 `{"type":"weekly"}`。可传 from/to 指定**输入测量记录的时间范围**。当前是同步返回报告，成功 201。

类型 basic/weekly/special/comparison 默认最近 7 天，monthly 默认最近 30 天，未传 type 默认 weekly；最大 366 天、最多 10000 条输入。各类型是现有同一规则的用途/窗口标记，不意味着 comparison 已实现两个独立周期对比或 special 是疾病专项模型。

返回字段：report_id、member_id、family_id、type、status、generated_at、from/to、snapshot_sha256、profile、medical_history、thresholds、record_ids、analysis、suggestions、data_quality、overall_score、limitations。

- analysis 为原 Dart 分析结果，包含 rule_version、analysis_status、attention_level、measurements 和 unsupported_metrics 等；新增字段应兼容。
- suggestions 为同一结果产生的建议，每项含 metric/text/basis；无关注项时允许为空。APP/TV 不再另造一套分析建议。
- profile、medical_history、thresholds 是生成时快照；更改档案或阈值不会改写旧报告。
- 当前规则分析心率和收缩/舒张压；其他 SDK 指标可返回数据，但不代表已经参与分析。没有支持指标时返回错误。
- 当前年龄、性别和病史未作为独立分析因子，data_quality 明确标识；overall_score=null，不能在 UI 填写假分数。保留 limitations 和分析免责声明。

查询历史：`GET /v1/members/{member_id}/reports`，支持 type、latest=true、from、to、limit、cursor；此处 from/to 筛选**报告生成时间**。默认 limit=20，latest=true 取 1 条；返回 items/next_cursor。详情 `GET /v1/reports/{report_id}`。查询不重新分析，生成失败不会返回假报告。POST 生成不是幂等操作，没有幂等键，响应超时后不要无条件重复创建，可先查询最近报告核对。

报告生成时，原规则触发项生成去重预警；当前没有新建定时分析/定时报告调度。`GET /v1/alerts` 支持 member_id、status=all/active/unread/read/ignored、level=ATTENTION/OBSERVE 和游标分页；active 当前等于 unread，不代表所有历史异常。

处理：`POST /v1/alerts/{alert_id}/action`，Body `{"action":"read"}` 或 `{"action":"ignore"}`。普通账号也可操作，状态家庭共享，返回 acted_by/acted_at；APP/TV 应同步刷新。预警不是疾病诊断，输入缺失或陈旧也不能当作生理异常。建议展示 metric/value/unit/level/message 及来源 report_id。

## 8. 设备、阈值和事件

普通账号通过 `/v1/devices/status` 获取 collector、terminal、devices；terminal 提供实际运行/网络/IP/存储/数据库/版本状态。`/v1/health` 只证明接口存活，不证明 SDK 已连表或分析可用。

设备管理仅管理员：GET devices；PATCH devices/{id} 重命名；POST device-commands 发 scan/connect/disconnect/sync，202 后用 command_id 查询结果；POST/DELETE devices/{id}/binding 绑定/解绑；POST devices/{id}/capture-authorization，confirmed=true/false 授予/撤销持续授权。命令缓存为进程内最近 100 条，重启后可能查不到；设备电量未知时返回 null，不显示 0%。

阈值：所有账号 GET members/{id}/thresholds；管理员 PATCH，Body 含 confirmed=true、metrics，可附 version 做版本冲突检查。`metrics` 可更新部分指标，值 null 移除该指标；只支持单位可核实的指标。恢复默认用 POST 同路径 `/reset`，Body `{"confirmed":true}`，恢复成未配置，不是内置医学正常范围。未配置不等于该成员所有指标正常。

事件采用引用通知，收到后重新查询业务详情。推荐先实现 HTTP 增量 `GET /v1/events?after=0`，每页最多 100 条；保存 data.next_sequence，直到 items 为空，之后携带上次序号继续。事件对象含 sequence、member_id（可空）、type、record_id 和 created_at；record_id 按 type 指向成员/报告/预警等资源，不总是测量记录 ID。

WSS 使用同一路径及 query，握手 Header 带 Bearer Token，服务端文本帧是与 HTTP 相同的包装及 items/next_sequence。先发初始页，再持续推送；服务器约 15 秒 ping，客户端正常 pong。当前全终端最多 2 条事件长连接，APP/TV 各自复用一条；超过时返回 EVENT_STREAM_LIMIT，可退回 HTTP 增量。断开后使用已处理序号补查并按 sequence 去重；服务端会持续检查 Token，失效时连接关闭。不支持把 Token 放 URL query。若客户端环境不能自定义 WSS 认证 Header，先用 HTTP 增量。

## 9. 模拟数据与联调验收

lab 业务实现与板端一致，但不连接蓝牙；刷新/蓝牙命令返回 LAB_HAS_NO_BLUETOOTH 是预期结果。仅 lab 额外允许管理员：

```http
POST /v1/lab/samples
```

```json
{"metric":"heart_rate","value":72,"source_record_id":"app-tv-example-unique-001"}
```

省略 measured_at 使用当前时间；source_record_id 每条新样本应唯一（1–100 位字母/数字/点/下划线/短横线）。202 后可能是待确认项或去重后的已存记录，应检查实际字段；待确认项按第 6 节确认归属，再查 measurements。重复提交不代表新增一条。模拟记录和由其生成的报告会明确标记模拟。

建议接入顺序：连接/证书 → 配对 → me/family/members → 档案与权限 → 已确认健康记录 → 报告/建议 → 预警 → 事件 → 实物 SDK 刷新。

交接验收应覆盖：普通账号能读全家且写档案被拒；管理员升降权对旧 Token 即时生效；空数据/可空分数正确展示；数据确认后可查且分页不重不漏；报告固定、建议同源、预警处理各端同步；模拟数据明显标识；换板端地址和证书后实际连通；真实刷新失败/部分失败/待确认有明确 UI。

目前已有核心 60、Flutter 24、Android 模拟器 6、主程序 HTTP 53 项通过的工程证据。实际 R76S/手表、连接重试、支持的历史类型、字段单位和后台长稳仍待硬件联调。旧 summary/trends/analysis HTTP 路由已移除；短信登录、云远程访问、OCR、收费、联系人/跨端系统通知同步等没有在本次接口中实现，不要据此安排为已具备能力。

## 10. 常见失败处理

- ECONNREFUSED：网络连接尚未建立；检查应用接口服务、地址、端口和转发。没有 HTTP 响应时不是鉴权失败。
- 401 AUTH_REQUIRED：未带/过期/被撤销 Token 或档案账号禁用；重新配对。401 PAIRING_INVALID：配对码过期、已用、被新码替换、尝试过多或签发人降权，生成新码。
- 403 ADMIN_REQUIRED：当前账号非管理员；刷新 me，隐藏相应写操作，不重复提交。
- 400 CURSOR_INVALID：首次移除 cursor，后续只传 next_cursor。其他 400 检查字段类型、日期和请求 Body。
- 404：检查真实 ID 与接口路径；归档资源不再常规可查。ROUTE_NOT_FOUND 也可能是路径本身不存在。
- 409 MEMBER_HAS_NO_DEVICE / DEVICE_SELECTION_REQUIRED / DEVICE_MEMBER_MISMATCH：补绑定、选择对应设备；SDK_BUSY 时等待已有命令。LAB_HAS_NO_BLUETOOTH 不应在模拟器反复重试。
- 409 NO_CONFIRMED_DATA：先采集并确认或选择有数据的时间范围；LAST_ADMIN_REQUIRED 不允许移除最后管理员；CONFIGURATION_CHANGED 先读取最新阈值版本。
- 413：缩小输入范围或 Body；422 NO_SUPPORTED_MEASUREMENTS：当前记录无受支持分析指标，不生成假报告。
- 503 ANALYSIS_NOT_READY / SDK_NOT_READY / SERVICE_UNAVAILABLE 等：稍后有限重试并保留原页面数据；HTTP 超时不能证明 POST 没执行，不自动重试创建档案/报告/兑换码。

错误 code 是机器可读标识，UI 文案由客户端映射。附录给出参数及模型；个别通用传输层错误以实际 HTTP 响应为准。

<!-- GENERATED_HTTP_REFERENCE -->

## 附录 A. 全部板端 HTTP 接口（41 项）

以下从随包 OpenAPI 生成。路径参数全部为必需字符串。成功响应均有 status/request_id/data 包装，以下返回类型指 **data 内部**。通用错误见第 10 节。无业务字段的成功 data 为 `{}`。

OpenAPI 对报告列表 limit 声明默认 100，而当前实现实际默认 20；客户端建议显式传 limit，行为以第 7 节为准。附录不修改已验收的契约文件。

### 基础

#### `GET /v1/health`

检查接口服务存活（不代表 SDK 已连接）。

权限：公开，无需 Token。成功状态：200。

不发送 JSON Body。

返回 data 为对象；基础状态内容见正文，空操作结果为 `{}`。

#### `GET /v1/version`

契约版本、数据库版本和指标目录。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

不发送 JSON Body。

返回 data 为对象；基础状态内容见正文，空操作结果为 `{}`。

### 家庭

#### `GET /v1/family`

当前家庭及管理员数量。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

不发送 JSON Body。

返回 data：`Family`，字段见附录 C。

#### `GET /v1/me`

当前账号、对应成员和实时权限。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

不发送 JSON Body。

返回 data：`Identity`，字段见附录 C。

#### `GET /v1/accounts`

管理员查询家庭登录账号。

权限：家庭管理员。成功状态：200。

不发送 JSON Body。

返回 data 字段：

- `items`：`array<Identity>`，可省略。

#### `PATCH /v1/accounts/{account_id}/role`

管理员修改账号角色，至少保留一名管理员。

权限：家庭管理员。成功状态：200。

参数：

- `account_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：`RolePatch`；字段如下。

- `role`：`string`，必需；枚举=["admin", "member"]。

返回 data：`Identity`，字段见附录 C。

### 认证

#### `POST /v1/pairings`

管理员签发一次性家庭配对码，默认普通成员。

权限：家庭管理员。成功状态：201。

绑定已有 member_id 时按该档案兑换当时的角色登录，邀请不修改角色；管理员通过成员 role 接口明确授予权限。未指定成员时创建独立账号。签发人被撤销管理员权限，未兑换邀请立即失效。板端可信管理页可用于首次管理员设置。

JSON Body：对象；字段如下。

- `role`：`string`，可省略；枚举=["member", "admin"]；声明默认="member"。
- `member_id`：`string`，可省略。

返回 data：`Pairing`，字段见附录 C。

#### `POST /v1/pairings/claim`

兑换配对码获取 Token；配对码两分钟、一次有效。

权限：公开，无需 Token。成功状态：201。

JSON Body：对象；字段如下。

- `code`：`string`，必需；格式="^[0-9]{8}$"。

返回 data：`PairingClaim`，字段见附录 C。

#### `DELETE /v1/sessions/current`

退出登录并撤销当前 Token。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

不发送 JSON Body。

返回 data 为对象；基础状态内容见正文，空操作结果为 `{}`。

### 成员

#### `GET /v1/members`

查询当前家庭全部有效成员。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

不发送 JSON Body。

返回 data 字段：

- `items`：`array<Member>`，可省略。

#### `POST /v1/members`

管理员添加完整家庭成员档案。

权限：家庭管理员。成功状态：201。

JSON Body：`MemberCreate`；字段如下。

- `name`：`string`，必需；最短=1；最长=64。
- `relation`：`string | null`，可省略；最长=256。
- `gender`：`string | null`，可省略；最长=256。
- `age`：`integer | null`，可省略；最小=0；最大=130。
- `birth_date`：`string | null`，可省略；格式类型="date"。
- `medical_history`：`string | null`，可省略；最长=8000；成员病史的文字摘要，与 medical-history 条目同源。设置此字段更新摘要条目；清空只移除摘要条目，不删除其他病史。
- `height_cm`：`number | null`，可省略；最小=0；最大=300。
- `weight_kg`：`number | null`，可省略；最小=0；最大=1000。
- `blood_type`：`string | null`，可省略。
- `phone`：`string | null`，可省略。
- `wechat`：`string | null`，可省略。
- `email`：`string | null`，可省略。

返回 data：`Member`，字段见附录 C。

#### `GET /v1/members/{member_id}`

获取成员完整档案。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

不发送 JSON Body。

返回 data：`Member`，字段见附录 C。

#### `PATCH /v1/members/{member_id}`

管理员局部更新档案，未传字段不覆盖。

权限：家庭管理员。成功状态：200。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：`MemberPatch`；字段如下。

- `name`：`string`，可省略；最短=1；最长=64。
- `relation`：`string | null`，可省略；最长=256。
- `gender`：`string | null`，可省略；最长=256。
- `age`：`integer | null`，可省略；最小=0；最大=130。
- `birth_date`：`string | null`，可省略；格式类型="date"。
- `medical_history`：`string | null`，可省略；最长=8000；成员病史的文字摘要，与 medical-history 条目同源。设置此字段更新摘要条目；清空只移除摘要条目，不删除其他病史。
- `height_cm`：`number | null`，可省略；最小=0；最大=300。
- `weight_kg`：`number | null`，可省略；最小=0；最大=1000。
- `blood_type`：`string | null`，可省略。
- `phone`：`string | null`，可省略。
- `wechat`：`string | null`，可省略。
- `email`：`string | null`，可省略。

返回 data：`Member`，字段见附录 C。

#### `DELETE /v1/members/{member_id}`

移出有效成员列表、停止采集和账号访问，保留历史记录。

权限：家庭管理员。成功状态：200。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

不发送 JSON Body。

返回 data 为对象；基础状态内容见正文，空操作结果为 `{}`。

#### `PATCH /v1/members/{member_id}/role`

管理员设置/取消成员管理员角色，人数不限。

权限：家庭管理员。成功状态：200。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：`RolePatch`；字段如下。

- `role`：`string`，必需；枚举=["admin", "member"]。

返回 data：`Member`，字段见附录 C。

#### `GET /v1/members/{member_id}/medical-history`

查询成员病史条目（与档案摘要同源）。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

不发送 JSON Body。

返回 data 字段：

- `items`：`array<HistoryEntry>`，可省略。

#### `POST /v1/members/{member_id}/medical-history`

管理员添加用户录入病史。

权限：家庭管理员。成功状态：201。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：`HistoryCreate`；字段如下。

- `name`：`string`，必需；最长=256。
- `category`：`string | null`，可省略；最长=256。
- `diagnosed_at`：`string | null`，可省略；格式类型="date"。
- `note`：`string | null`，可省略；最长=4000。

返回 data：`HistoryEntry`，字段见附录 C。

#### `PATCH /v1/members/{member_id}/medical-history/{entry_id}`

管理员修改病史条目。

权限：家庭管理员。成功状态：200。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。
- `entry_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：`HistoryPatch`；字段如下。

- `name`：`string`，可省略；最长=256。
- `category`：`string | null`，可省略；最长=256。
- `diagnosed_at`：`string | null`，可省略；格式类型="date"。
- `note`：`string | null`，可省略；最长=4000。

返回 data：`HistoryEntry`，字段见附录 C。

#### `DELETE /v1/members/{member_id}/medical-history/{entry_id}`

管理员删除病史条目。

权限：家庭管理员。成功状态：200。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。
- `entry_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

不发送 JSON Body。

返回 data 为对象；基础状态内容见正文，空操作结果为 `{}`。

### 健康数据

#### `GET /v1/members/{member_id}/measurements`

查询完整已确认健康数据和 SDK 扩展字段。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

该 GET 读取板端历史数据库。需要从手表取新数据时先 POST refresh，等待其结束/确认保存后再调用本接口。sdk_record 的 value=null，完整 SDK 数据在 sdk_payload/sdk_payloads 中。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。
- `limit`（query，`integer`，可省略）：声明默认=100；最小=1；最大=200。
- `cursor`（query，`string`，可省略）：首次查询不勾选；后续只填响应 next_cursor，不能填页码 1。
- `metric`（query，`string`，可省略）：枚举=["heart_rate", "steps", "distance", "calories", "deep_sleep_seconds", "light_sleep_seconds", "rem_sleep_seconds", "systolic_blood_pressure", "diastolic_blood_pressure", "blood_oxygen", "respiration_rate", "hrv", "blood_glucose_vendor", "temperature_integer", "temperature_fraction", "sdk_record"]；不勾选则查询全部指标。
- `from`（query，`string`，可省略）：格式类型="date-time"；包含起点，首次可不勾选。
- `to`（query，`string`，可省略）：格式类型="date-time"；包含终点，首次可不勾选。

不发送 JSON Body。

返回 data：`MeasurementsPage`，字段见附录 C。

#### `POST /v1/members/{member_id}/refresh`

请求板端调用玉成 SDK 刷新手表数据。

权限：家庭账号（含普通成员和管理员）。成功状态：202。

同成员/设备并发刷新合并；202 只是接受。串行读取 10 类已接入历史命令，单类超时 45 秒，最长约 465 秒。不支持、断开、部分失败会显式返回。lab 没有真实蓝牙，不伪造成功。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：对象；字段如下。

- `device_id`：`string`，可省略。

返回 data：`Refresh`，字段见附录 C。

#### `GET /v1/refreshes/{refresh_id}`

查询 SDK 刷新结果及已保存/待确认数量。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

参数：

- `refresh_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

不发送 JSON Body。

返回 data：`Refresh`，字段见附录 C。

### 报告

#### `POST /v1/members/{member_id}/reports`

板端使用原 Dart 规则生成并保存统一报告与建议。

权限：家庭账号（含普通成员和管理员）。成功状态：201。

未指定范围时 weekly/basic/special/comparison 为最近 7 天，monthly 最近 30 天；最大 366 天/10000 条已确认记录。档案、病史和阈值保存快照。当前原规则不使用年龄/病史为分析因子，不返回虚构评分。失败不生成假报告。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：`ReportRequest`；字段如下。

- `type`：`string`，可省略；枚举=["basic", "weekly", "special", "comparison", "monthly"]；声明默认="weekly"。
- `from`：`string`，可省略；格式类型="date-time"。
- `to`：`string`，可省略；格式类型="date-time"。

返回 data：`Report`，字段见附录 C。

#### `GET /v1/members/{member_id}/reports`

查询报告历史或某类型最新报告。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。
- `limit`（query，`integer`，可省略）：声明默认=100；最小=1；最大=200。
- `cursor`（query，`string`，可省略）：首次查询不勾选；后续只填响应 next_cursor，不能填页码 1。
- `type`（query，`string`，可省略）：枚举=["basic", "weekly", "special", "comparison", "monthly"]。
- `latest`（query，`boolean`，可省略）：声明默认=false。
- `from`（query，`string`，可省略）：格式类型="date-time"；报告生成时间起点。
- `to`（query，`string`，可省略）：格式类型="date-time"；报告生成时间终点。

不发送 JSON Body。

返回 data 字段：

- `items`：`array<Report>`，必需。
- `next_cursor`：`string | null`，必需；下一页原样回传；null 表示没有下一页。首次查询不发送 cursor。

#### `GET /v1/reports/{report_id}`

读取固定报告快照，查询不重新分析。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

参数：

- `report_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

不发送 JSON Body。

返回 data：`Report`，字段见附录 C。

### 预警

#### `GET /v1/alerts`

查询报告规则产生的家庭预警和历史处理状态。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

原规则在报告生成时产生关注项；缺失/过期输入不伪造生理预警。active 指尚未处理的 unread；处理状态家庭共享。

参数：

- `limit`（query，`integer`，可省略）：声明默认=100；最小=1；最大=200。
- `cursor`（query，`string`，可省略）：首次查询不勾选；后续只填响应 next_cursor，不能填页码 1。
- `member_id`（query，`string`，可省略）。
- `status`（query，`string`，可省略）：枚举=["all", "active", "unread", "read", "ignored"]；声明默认="all"。
- `level`（query，`string`，可省略）：枚举=["ATTENTION", "OBSERVE"]。

不发送 JSON Body。

返回 data 字段：

- `items`：`array<Alert>`，必需。
- `next_cursor`：`string | null`，必需；下一页原样回传；null 表示没有下一页。首次查询不发送 cursor。

#### `POST /v1/alerts/{alert_id}/action`

标记预警已读/忽略，记录处理账号并同步各端。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

参数：

- `alert_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：对象；字段如下。

- `action`：`string`，必需；枚举=["read", "ignore"]。

返回 data：`Alert`，字段见附录 C。

### 设置

#### `GET /v1/members/{member_id}/thresholds`

查询成员已确认阈值，默认未配置。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

不发送 JSON Body。

返回 data：`Thresholds`，字段见附录 C。

#### `PATCH /v1/members/{member_id}/thresholds`

管理员确认修改阈值；不接受未知单位指标。

权限：家庭管理员。成功状态：200。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：`ThresholdPatch`；字段如下。

- `confirmed`：`boolean`，必需；枚举=[true]。
- `version`：`integer`，可省略。
- `metrics`：`map<string,object | null>`，必需。

返回 data：`Thresholds`，字段见附录 C。

#### `POST /v1/members/{member_id}/thresholds/reset`

管理员确认恢复未配置默认状态。

权限：家庭管理员。成功状态：200。

参数：

- `member_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：对象；字段如下。

- `confirmed`：`boolean`，必需；枚举=[true]。
- `version`：`integer`，可省略。

返回 data：`Thresholds`，字段见附录 C。

### 设备

#### `GET /v1/devices`

管理员查询设备、成员绑定及采集授权。

权限：家庭管理员。成功状态：200。

不发送 JSON Body。

返回 data 字段：

- `items`：`array<Device>`，可省略。

#### `GET /v1/devices/status`

查询真实终端状态、SDK 连接及设备列表。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

不发送 JSON Body。

返回 data：`DeviceStatus`，字段见附录 C。

#### `PATCH /v1/devices/{device_id}`

管理员重命名设备，SDK 重发现不会覆盖名称。

权限：家庭管理员。成功状态：200。

参数：

- `device_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：对象；字段如下。

- `name`：`string`，必需；最短=1；最长=64。

返回 data：`Device`，字段见附录 C。

#### `POST /v1/devices/{device_id}/binding`

管理员将手表绑定到家庭成员。

权限：家庭管理员。成功状态：200。

参数：

- `device_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：对象；字段如下。

- `member_id`：`string`，必需。

返回 data 为对象；基础状态内容见正文，空操作结果为 `{}`。

#### `DELETE /v1/devices/{device_id}/binding`

管理员解绑，停止新增授权保存，保留历史。

权限：家庭管理员。成功状态：200。

参数：

- `device_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

不发送 JSON Body。

返回 data 为对象；基础状态内容见正文，空操作结果为 `{}`。

#### `POST /v1/devices/{device_id}/capture-authorization`

管理员明确授权/撤销新读数持续保存。

权限：家庭管理员。成功状态：200。

参数：

- `device_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：对象；字段如下。

- `confirmed`：`boolean`，必需。

返回 data 为对象；基础状态内容见正文，空操作结果为 `{}`。

#### `POST /v1/device-commands`

管理员发起真实 SDK 扫描/连接/断开/同步。

权限：家庭管理员。成功状态：202。

JSON Body：对象；字段如下。

- `type`：`string`，必需；枚举=["scan", "connect", "disconnect", "sync"]。
- `device_id`：`string`，可省略。

返回 data：`Command`，字段见附录 C。

#### `GET /v1/device-commands/{command_id}`

查询设备命令执行结果（进程内最近 100 条）。

权限：家庭管理员。成功状态：200。

参数：

- `command_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

不发送 JSON Body。

返回 data：`Command`，字段见附录 C。

### 采集确认

#### `GET /v1/pending-measurements`

管理员查询尚未确认的 SDK 记录。

权限：家庭管理员。成功状态：200。

不发送 JSON Body。

返回 data 字段：

- `items`：`array<PendingMeasurement>`，可省略。

#### `POST /v1/pending-measurements/{pending_id}/confirm`

管理员明确确认记录归属并入库。

权限：家庭管理员。成功状态：201。

参数：

- `pending_id`（path，`string`，必需）：请从相关接口响应复制真实 ID。

JSON Body：对象；字段如下。

- `confirmed`：`boolean`，必需；枚举=[true]。
- `member_id`：`string`，可省略。

返回 data：`Measurement`，字段见附录 C。

### 事件

#### `GET /v1/events`

游标补查变化事件，支持同路径 WSS 升级。

权限：家庭账号（含普通成员和管理员）。成功状态：200。

参数：

- `after`（query，`integer`，可省略）：声明默认=0；最小=0。

不发送 JSON Body。

返回 data 字段：

- `items`：`array<object>`，可省略。
- `next_sequence`：`integer`，可省略。

## 附录 B. lab 唯一额外接口

`POST /v1/lab/samples`：管理员；成功 202；仅 lab 存在。请求必填 metric、value、source_record_id，可选 measured_at。返回包装内为待确认记录或已保存的去重记录，完整流程见第 9 节。实际板端不存在这个接口；APP/TV 正常业务不能依赖它。

## 附录 C. 公共 JSON 模型

字段约束依据随包 OpenAPI。模型只列已声明字段，SDK 扩展及分析结果包含开放对象；客户端须兼容额外字段。可省略与可空是不同含义，nullable 才允许显式 null。请求模型 strict 表示不能额外发送未声明的字段。

### `ApiError`

- `status`：`string`，必需；枚举=["error"]。
- `request_id`：`string`，必需。
- `error`：`object`，必需。
  内部字段：`code` (string)。

### `Member`

- `name`：`string`，必需；最短=1；最长=64。
- `relation`：`string | null`，可省略；最长=256。
- `gender`：`string | null`，可省略；最长=256。
- `age`：`integer | null`，可省略；最小=0；最大=130。
- `birth_date`：`string | null`，可省略；格式类型="date"。
- `medical_history`：`string | null`，可省略；最长=8000；成员病史的文字摘要，与 medical-history 条目同源。设置此字段更新摘要条目；清空只移除摘要条目，不删除其他病史。
- `height_cm`：`number | null`，可省略；最小=0；最大=300。
- `weight_kg`：`number | null`，可省略；最小=0；最大=1000。
- `blood_type`：`string | null`，可省略。
- `phone`：`string | null`，可省略。
- `wechat`：`string | null`，可省略。
- `email`：`string | null`，可省略。
- `id`：`string`，必需。
- `member_id`：`string`，必需。
- `family_id`：`string`，必需。
- `role`：`string`，必需；枚举=["admin", "member"]。
- `has_device`：`boolean`，可省略。
- `updated_at`：`string`，可省略；格式类型="date-time"。

### `MemberCreate`

- `name`：`string`，必需；最短=1；最长=64。
- `relation`：`string | null`，可省略；最长=256。
- `gender`：`string | null`，可省略；最长=256。
- `age`：`integer | null`，可省略；最小=0；最大=130。
- `birth_date`：`string | null`，可省略；格式类型="date"。
- `medical_history`：`string | null`，可省略；最长=8000；成员病史的文字摘要，与 medical-history 条目同源。设置此字段更新摘要条目；清空只移除摘要条目，不删除其他病史。
- `height_cm`：`number | null`，可省略；最小=0；最大=300。
- `weight_kg`：`number | null`，可省略；最小=0；最大=1000。
- `blood_type`：`string | null`，可省略。
- `phone`：`string | null`，可省略。
- `wechat`：`string | null`，可省略。
- `email`：`string | null`，可省略。

该请求对象不接受未声明字段。

### `MemberPatch`

- `name`：`string`，可省略；最短=1；最长=64。
- `relation`：`string | null`，可省略；最长=256。
- `gender`：`string | null`，可省略；最长=256。
- `age`：`integer | null`，可省略；最小=0；最大=130。
- `birth_date`：`string | null`，可省略；格式类型="date"。
- `medical_history`：`string | null`，可省略；最长=8000；成员病史的文字摘要，与 medical-history 条目同源。设置此字段更新摘要条目；清空只移除摘要条目，不删除其他病史。
- `height_cm`：`number | null`，可省略；最小=0；最大=300。
- `weight_kg`：`number | null`，可省略；最小=0；最大=1000。
- `blood_type`：`string | null`，可省略。
- `phone`：`string | null`，可省略。
- `wechat`：`string | null`，可省略。
- `email`：`string | null`，可省略。

该请求对象不接受未声明字段。

### `RolePatch`

- `role`：`string`，必需；枚举=["admin", "member"]。

该请求对象不接受未声明字段。

### `Identity`

- `account_id`：`string`，必需。
- `member_id`：`string | null`，可省略。
- `family_id`：`string`，必需。
- `role`：`string`，必需；枚举=["admin", "member"]。
- `active`：`boolean`，可省略。
- `permissions`：`object`，可省略。
  内部字段：`read_family_health` (boolean)、`manage_family` (boolean)。

### `Family`

- `family_id`：`string`，可省略。
- `terminal_id`：`string`，可省略。
- `member_count`：`integer`，可省略。
- `administrator_count`：`integer`，可省略。
- `ordinary_member_can_view`：`string`，可省略；枚举=["whole_family"]。

### `Pairing`

- `code`：`string`，可省略；格式="^[0-9]{8}$"。
- `expires_at`：`string`，可省略；格式类型="date-time"。
- `terminal_id`：`string`，可省略。
- `role`：`string`，可省略；枚举=["admin", "member"]。
- `member_id`：`string | null`，可省略。

### `PairingClaim`

- `token`：`string`，必需；复制此字段原文到 Apifox Auth 的 Bearer Token 输入框；不要加 {{}}、引号或 Bearer 前缀。
- `terminal_id`：`string`，可省略。
- `identity`：`Identity`，必需。

### `HistoryEntry`

- `id`：`string`，可省略。
- `member_id`：`string`，可省略。
- `name`：`string`，可省略。
- `category`：`string | null`，可省略。
- `diagnosed_at`：`string | null`，可省略；格式类型="date"。
- `note`：`string | null`，可省略。
- `source`：`string`，可省略。
- `summary_text`：`string`，可省略。
- `updated_at`：`string`，可省略；格式类型="date-time"。

### `HistoryCreate`

- `name`：`string`，必需；最长=256。
- `category`：`string | null`，可省略；最长=256。
- `diagnosed_at`：`string | null`，可省略；格式类型="date"。
- `note`：`string | null`，可省略；最长=4000。

该请求对象不接受未声明字段。

### `HistoryPatch`

- `name`：`string`，可省略；最长=256。
- `category`：`string | null`，可省略；最长=256。
- `diagnosed_at`：`string | null`，可省略；格式类型="date"。
- `note`：`string | null`，可省略；最长=4000。

该请求对象不接受未声明字段。

### `Measurement`

- `record_id`：`string`，必需。
- `member_id`：`string`，必需。
- `device_id`：`string`，可省略。
- `metric`：`string`，必需；枚举=["heart_rate", "steps", "distance", "calories", "deep_sleep_seconds", "light_sleep_seconds", "rem_sleep_seconds", "systolic_blood_pressure", "diastolic_blood_pressure", "blood_oxygen", "respiration_rate", "hrv", "blood_glucose_vendor", "temperature_integer", "temperature_fraction", "sdk_record"]。
- `value`：`number | null`，必需。
- `unit`：`string`，必需；无法核实厂家单位时为 vendor_defined，不做假换算。
- `measured_at`：`string`，必需；格式类型="date-time"。
- `received_at`：`string`，可省略；格式类型="date-time"。
- `period_start`：`string`，可省略；格式类型="date-time"。
- `source`：`string`，可省略；枚举=["yucheng_sdk", "lab_test_input"]。
- `simulated`：`boolean`，可省略。
- `confirmed`：`boolean`，必需。
- `record_kind`：`string`，可省略；枚举=["measurement", "sdk_record"]。
- `source_kind`：`string`，可省略。
- `sdk_payload`：`object`，可省略；该健康记录的 SDK 扩展字段原样保留。
- `sdk_payloads`：`map<string,object>`，可省略；相同读数从不同 SDK 回调类型收到时，按类型保留全部字段。
- `time_source`：`string`，可省略。
- `source_record_id`：`string`，可省略。
- `quality`：`string`，可省略。

### `MeasurementsPage`

- `items`：`array<Measurement>`，必需。
- `next_cursor`：`string | null`，必需；下一页原样回传；null 表示没有下一页。首次查询不发送 cursor。
- `member_id`：`string`，可省略。
- `family_id`：`string`，可省略。
- `data_source`：`string`，可省略；枚举=["local_confirmed_history"]。

### `PendingMeasurement`

- `pending_id`：`string`，可省略。
- `device_id`：`string`，可省略。
- `metric`：`string`，可省略；枚举=["heart_rate", "steps", "distance", "calories", "deep_sleep_seconds", "light_sleep_seconds", "rem_sleep_seconds", "systolic_blood_pressure", "diastolic_blood_pressure", "blood_oxygen", "respiration_rate", "hrv", "blood_glucose_vendor", "temperature_integer", "temperature_fraction", "sdk_record"]。
- `value`：`number | null`，可省略。
- `unit`：`string`，可省略。
- `measured_at`：`string`，可省略；格式类型="date-time"。
- `requires_confirmation`：`boolean`，可省略。
- `source`：`string`，可省略。
- `simulated`：`boolean`，可省略。
- `sdk_payload`：`object`，可省略。
- `sdk_payloads`：`object`，可省略。

### `Thresholds`

- `member_id`：`string`，可省略。
- `version`：`integer`，可省略。
- `metrics`：`map<string,object>`，可省略。
- `updated_by`：`string`，可省略。
- `updated_at`：`string`，可省略；格式类型="date-time"。

### `ThresholdPatch`

- `confirmed`：`boolean`，必需；枚举=[true]。
- `version`：`integer`，可省略。
- `metrics`：`map<string,object | null>`，必需。

该请求对象不接受未声明字段。

### `Refresh`

- `refresh_id`：`string`，必需。
- `family_id`：`string`，可省略。
- `member_id`：`string`，必需。
- `device_id`：`string`，可省略。
- `command_id`：`string`，可省略。
- `status`：`string`，必需；枚举=["accepted", "running", "succeeded", "requires_confirmation", "failed"]。
- `created_at`：`string`，可省略；格式类型="date-time"。
- `finished_at`：`string`，可省略；格式类型="date-time"。
- `saved_count`：`integer`，可省略。
- `pending_count`：`integer`，可省略。
- `error_code`：`string | null`，可省略。
- `failed_history_types`：`array<string>`，可省略。
- `source`：`string`，可省略；枚举=["board_sdk"]。
- `read_finished_at`：`string`，可省略；格式类型="date-time"；SDK 读取完成时间；待确认时尚不是最终入库完成。

### `ReportRequest`

- `type`：`string`，可省略；枚举=["basic", "weekly", "special", "comparison", "monthly"]；声明默认="weekly"。
- `from`：`string`，可省略；格式类型="date-time"。
- `to`：`string`，可省略；格式类型="date-time"。

该请求对象不接受未声明字段。

### `Report`

- `report_id`：`string`，必需。
- `family_id`：`string`，可省略。
- `member_id`：`string`，必需。
- `type`：`string`，可省略。
- `status`：`string`，必需；枚举=["complete"]。
- `generated_at`：`string`，可省略；格式类型="date-time"。
- `generated_by`：`string`，可省略。
- `from`：`string`，可省略；格式类型="date-time"。
- `to`：`string`，可省略；格式类型="date-time"。
- `snapshot_sha256`：`string`，可省略。
- `profile`：`Member`，可省略。
- `medical_history`：`array<HistoryEntry>`，可省略。
- `thresholds`：`Thresholds`，可省略。
- `analysis`：`object`，必需；原 Dart 引擎结果，含规则版本、指标分析和关注级别；不生成诊断或疾病概率。
- `suggestions`：`array<object>`，必需。
- `data_quality`：`object`，必需。
  内部字段：`record_count` (integer)、`profile_context_used` (boolean)、`medical_history_used` (boolean)、`all_inputs_confirmed` (boolean)、`simulated_input` (boolean)。
- `record_ids`：`array<string>`，可省略。
- `overall_score`：`number | null`，可省略。
- `limitations`：`array<string>`，可省略。

### `Alert`

- `alert_id`：`string`，可省略。
- `member_id`：`string`，可省略。
- `family_id`：`string`，可省略。
- `member_name`：`string`，可省略。
- `metric`：`string`，可省略。
- `value`：`number`，可省略。
- `unit`：`string`，可省略。
- `measured_at`：`string`，可省略；格式类型="date-time"。
- `level`：`string`，可省略；枚举=["ATTENTION", "OBSERVE"]。
- `status`：`string`，可省略；枚举=["unread", "read", "ignored"]。
- `created_at`：`string`，可省略；格式类型="date-time"。
- `message`：`string`，可省略。
- `report_id`：`string`，可省略。
- `trigger`：`object`，可省略。
- `acted_by`：`string`，可省略。
- `acted_at`：`string`，可省略；格式类型="date-time"。

### `Device`

- `device_id`：`string`，可省略。
- `name`：`string`，可省略。
- `sdk_name`：`string`，可省略。
- `type`：`string`，可省略。
- `simulated`：`boolean`，可省略。
- `battery_level`：`integer | null`，可省略。
- `member_id`：`string | null`，可省略。
- `capture_authorized`：`boolean`，可省略。

### `DeviceStatus`

- `family_id`：`string`，可省略。
- `collector`：`object`，可省略；玉成 SDK 实际连接、命令和历史类型状态；lab 明确标记模拟器。
- `terminal`：`object`，可省略。
  内部字段：`service_running` (boolean)、`network_connected` (boolean)、`ip` (string | null)、`storage_total_bytes` (integer)、`storage_used_bytes` (integer)、`database_size_bytes` (integer)、`database_ok` (boolean)、`app_version` (string)、`android_version` (string)、`firmware_build` (string)、`lab_mode` (boolean)、`updated_at` (string)。
- `devices`：`array<Device>`，可省略。

### `Command`

- `command_id`：`string`，可省略。
- `type`：`string`，可省略；枚举=["scan", "connect", "disconnect", "sync"]。
- `device_id`：`string | null`，可省略。
- `status`：`string`，可省略；枚举=["accepted", "running", "succeeded", "failed"]。
- `created_at`：`string`，可省略；格式类型="date-time"。
- `finished_at`：`string`，可省略；格式类型="date-time"。
- `error_code`：`string | null`，可省略。
- `failed_history_types`：`array<string>`，可省略。

### 原分析 `Report.analysis` 的展示字段

当前原规则返回 attention_level=INPUT_REVIEW_REQUIRED / ATTENTION / OBSERVE / NO_RULE_TRIGGERED。NO_RULE_TRIGGERED 只表示没有规则关注项，不能译成已确诊健康。analysis_status 通常为 evaluated；unsupported_metrics 是未参与分析的指标。诊断和疾病概率不提供，字段 diagnosis/disease_probability 为 null。

analysis.measurements 每项含 metric、value、unit、measured_at、可空 reference_low/reference_high/reference_source、triggers、warnings 和 no_rule_triggered_is_not_proof_of_health。triggers 每项至少有 code/level，可有额外趋势依据；warnings 为提示数组。建议 text 来自报告 suggestions，客户端不要把触发 code 直接当用户文案。quality=timestamp_unverified/unmapped_sdk_record 的原始记录应区别于 quality=valid 的标准值。

### 对接交付约定

以随包 OpenAPI 定义及本文已说明的实现差异为准。若后续板端契约变化，由板端同步新的版本和文档；请勿把当前快照当作已经完成实物验收或永远不变的字段承诺。
