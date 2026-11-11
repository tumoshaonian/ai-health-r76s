# 家庭接口 2.0：主程序与 Apifox 测试

本说明用于当前唯一 Flutter 工程 `android_app`。APP/TV 尚未接入，测试请求直接访问运行中的板端应用。

## 1. 启动

Android Studio 打开 `android_app`，选择 Android 模拟器 `FamilyHealth_Lab_API35` 和运行配置「主程序·模拟器与Apifox」，运行 `lib/main.dart`。不能选择 Windows 桌面设备。启动后点击「启动接口服务（无需手表）」。

在该目录的终端执行 `./connect-apifox.ps1`，把模拟器端口转到电脑。Apifox 的服务地址设为 `http://127.0.0.1:18101`，重新导入 `configs/board_lab_openapi.json`，更新已有接口与响应模型。不要沿用旧 1.2 接口的「200 且无 Body」响应定义。

无手表时 lab 包可以测试数据库、权限、报告和查询；不能读取真实蓝牙。板端实际安装的是 `board` ARM64 包，HTTPS/WSS 18100，使用终端证书指纹校验；不要将 lab 的明文地址用于板端部署。

## 2. 获取权限和真实成员 ID

1. 在板端管理页点击「生成两分钟管理员配对码」。选中成员时明确把该档案设置为管理员；未选成员时使用终端本地管理员身份。此按钮是可信本地管理入口。
2. 调用 `POST /v1/pairings/claim`，JSON Body 为 `{"code":"屏幕上的八位配对码"}`。成功状态码 201，复制 `data.token`。
3. Apifox 的 Auth 选择 Bearer Token，输入 Token 原文，不加 `Bearer `、双引号或 `{{}}`。删除重复的手写 Authorization Header。若手动写 Header，则名称是 `Authorization`，值是 `Bearer 空格加Token`。
4. `GET /v1/me` 查看当前角色；`GET /v1/members` 获取成员，使用响应中的真实 `member_id`，不是数字 1。

配对码两分钟内只能兑换一次；兑换后再次使用会失败，这是预期行为。Token 有效期 30 天，可用 `DELETE /v1/sessions/current` 提前退出；两分钟限制不适用于已兑换的 Token。已有会话升级时保留，角色每次从数据库读取。

管理员可以 `POST /v1/pairings` 签发邀请。指定 `member_id` 就绑定该档案当前角色，邀请本身不授予管理员；需要提权时先明确 `PATCH /v1/members/{member_id}/role`，Body 为 `{"role":"admin"}`。不指定成员时，可用 `role=member/admin` 创建独立账号。签发管理员被降级/归档，未兑换的邀请失效。管理员数量不限，不能删除或降级最后一个管理员。

## 3. 测试完整档案

`POST /v1/members`，例如：

```json
{"name":"测试家人","relation":"父亲","gender":"男","age":65,"medical_history":"本人填写的病史"}
```

后续 `PATCH /v1/members/{member_id}` 可以只传要修改的字段；还支持 `birth_date`、`height_cm`、`weight_kg`、`blood_type`、`phone`、`wechat`、`email`。已有生日时年龄按生日计算。病史摘要和 `medical-history` 条目共用同一数据来源；可用对应条目接口增加、修改、删除。删除成员是归档，保留已保存历史并停止该成员账号访问及绑定采集。

普通家庭账号可查看全家数据、触发刷新、生成和查看报告、处理家庭预警；修改档案、角色、阈值、设备及采集确认需管理员。

## 4. 健康数据：读取手表和查询分开

实际链路：客户端请求刷新 → 板端调用玉成 SDK → 确认归属/已有持续采集授权 → 加密 SQLite 保存 → 客户端查询。

- `POST /v1/members/{member_id}/refresh`：Body `{}`；有多个设备时传 `device_id`。202 只代表任务被接受。
- `GET /v1/refreshes/{refresh_id}`：轮询 `status`，可能是 accepted、running、requires_confirmation、succeeded、failed；查看 `error_code`、`failed_history_types`、`saved_count` 和 `pending_count`。SDK 串行历史读取最多约 465 秒，客户端不要将短 HTTP 超时当成采集完成。
- 待确认时，管理员查询 `GET /v1/pending-measurements`，对实际待确认 ID 调用 `POST /v1/pending-measurements/{id}/confirm`，Body `{"confirmed":true,"member_id":"实际成员ID"}`。未确认数据不进入健康数据库。已有明确持续授权且时间归属确定的数据自动入库。
- `GET /v1/members/{member_id}/measurements`：读取已确认历史，不会每次 GET 都重新连接手表。支持 `metric`、ISO8601 的 `from/to`、`limit`（1–200）和 `cursor`。第一次不传 cursor；下一页原样传上次的 `data.next_cursor`，为 null 时结束。不能填 `cursor=1`。

每条记录包含指标、单位、时间、设备、来源、确认信息和 SDK 扩展 `sdk_payload/sdk_payloads`，客户端按需选字段。未映射记录是 `sdk_record`，值为 null；原厂未知单位保持 `vendor_defined`。缺少 SDK 时间戳的数据保留原记录并标记质量，不编造正常读数。并非每个 SDK 字段都对应当前手表支持的能力。

lab 没有真实蓝牙，刷新返回 `LAB_HAS_NO_BLUETOOTH`，不伪造同步成功。要查询测试数据，可用管理员 `POST /v1/lab/samples`：

```json
{"metric":"heart_rate","value":72,"measured_at":"替换为当前真实ISO8601时间","source_record_id":"apifox-example-unique-001"}
```

然后按返回的 pending_id 确认归属，再查询 measurements。此数据会标记 `simulated=true`，不得作为硬件读数。

## 5. 统一报告、建议和预警

`POST /v1/members/{member_id}/reports`，Body 可为 `{}` 或 `{"type":"weekly"}`，还可传 `from/to`。支持 basic、weekly、special、comparison、monthly；默认 weekly 最近七天，monthly 最近三十天，其他类型只是同一规则的时间窗口/用途标记，不代表新的模型。时间范围不超过 366 天，最多 10000 条输入，超出需缩小范围。

返回报告 ID、原分析 `analysis`、同源 `suggestions`、输入快照和数据质量。`GET /v1/members/{member_id}/reports` 查询历史，可传 type/from/to/latest/limit/cursor，其中列表的 from/to 筛选报告生成时间，latest=true 取最新一份；`GET /v1/reports/{report_id}` 取固定快照。修改档案或阈值不会改写旧报告，GET 不重新计算。无数据或引擎失败会明确报错。

原引擎是规则分析，没有在本轮新增模型。当前规则不使用年龄、性别、病史作为判断因子；报告虽保存这些上下文，也明确标记未参与分析。综合分数 `overall_score=null`，不生成虚构评分或疾病概率。

阈值 `GET/PATCH /v1/members/{member_id}/thresholds`；修改需 `confirmed=true`，如 `{"confirmed":true,"metrics":{"heart_rate":{"min":50,"max":90}}}`。数字仅用于接口示例，不是医学建议。默认未配置；`POST .../thresholds/reset` 恢复为未配置。

报告生成时，真实规则触发结果会形成去重预警。`GET /v1/alerts` 查询，`POST /v1/alerts/{alert_id}/action`，Body `{"action":"read"}` 或 `{"action":"ignore"}`。处理状态家庭共享并记录账号。当前未新增定时报告或持续分析调度，收到数据不等于立即生成新报告。

旧 `/summary`、`/trends`、`/analysis` HTTP 路由已移除；手机/TV 后续对接完整记录和统一 reports。终端状态用 `GET /v1/devices/status`，事件用 `/v1/events` 或原 WSS。

## 6. 自动验收

运行主程序和端口映射后，在工程根目录执行 `python scripts/accept_family_api.py --output acceptance/family-api-20261101/manual-api-checks.json`，输入新管理员配对码。脚本会创建明确标记的模拟成员和五条模拟数据，保留原成员资料；临时 Token 只在内存中使用并撤销。它会写入测试数据，请不要把该输出文件当作本轮已交付的固定验收文件覆盖。

设备原生测试先安装对应 androidTest APK，再在 `android_app` 执行 `./test-device.ps1 -Serial emulator-5554 -Flavor lab`。脚本显式指定测试类，避免旧平台测试运行器扫描整个 Flutter APK 时触发启动超时。
