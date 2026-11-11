# 无屏接口 2.1 实施与验收说明

日期：2026-11-05。唯一应用仍为 `android_app`，没有新增独立后台。当前是工程候选；真实板卡、Wi-Fi/蓝牙模块、系统签名及并发手表验收不在本机证据范围内。

## Android APP 首次配网

未认领盒子在热点就绪后接受 `POST /v1/setup/provisioning-sessions`。请求体仅含 `setup_key`，成功返回 `token` 和 `expires_at`。授权有效 10 分钟，写操作限热点就绪阶段，切网后可以查询该授权创建的任务。配对完成后，首次配网授权失效，后续配网仍走管理员权限。盒子配对码通过原 `POST /v1/setup/claim` 使用。

出厂调试工具 `scripts/board_setup_usb.py export --serial <设备序列号> --output <私有材料.json> --qr-payload <私有二维码内容.json>` 导出两份独立文件。把二维码文件的完整 JSON 作为标签二维码内容，用私有材料中的 `code` 印制配对码。两份文件都含设备凭据，应交给受控的标签制作流程。普通调试设备导出使用 USB 和 `run-as`，正式固件需采用厂商出厂入口。已有盒子升级后首次运行会补生成 `setup_key`，沿用原设备 ID、热点资料和配对码。

手机在登录页选择「设置或发现盒子」，读取标签并按系统提示连热点。在 APP 中选择家庭 Wi-Fi 并提交后，手机切回该网络，APP 用 mDNS 按设备 ID 发现盒子并验证标签上的 HTTPS 证书指纹。进入配对页面后输入机身配对码。Android 热点连接需要 Android 10 或更新版本，Android 11 起可以通过系统确认页将家庭 Wi-Fi 加入手机。

真机验收用未认领的设备。从断电开机开始，检查热点出现、正确和错误 Wi-Fi 密码、切网后发现及认领、盒子重启后优先恢复家庭 Wi-Fi。已联网后在 APP「设备 → 添加手表」检查板端本次扫描、绑定成员、连接和断线重连。板端固件需要开机运行、热点和静默入网权限。

R76S Android 14 Tablet 固件的预装模块、签名配置和验收步骤见 [固件预装说明](../firmware/r76s/README.md)。

## 已写入代码的接口

- `GET /v1/setup/status`：无需 Token 获取最小初始化状态、稳定 ID 和网络能力；不返回 SSID、code、密码或家庭数据。
- `POST /v1/setup/claim` 使用盒子固定配对码登录。首次建立盒子管理员，后续默认创建独立的管理员账号。同一 `Idempotency-Key` 可在 120 秒内重取同次结果。
- `POST /v1/setup/wifi/scans`、`GET /v1/setup/wifi/scans/{scan_id}`：异步新扫描及本次结果，结果有效 60 秒。
- `POST /v1/setup/wifi/connections`、`GET /v1/setup/wifi/connections/{connection_id}`：单任务切网、幂等重试、加密保存、失败恢复、重启后明确中断。响应写出并 flush 后才执行网络切换；结果保存 24 小时。
- `POST /v1/sessions/refresh`：访问令牌 30 天；续期凭据成功轮换后重新计算 180 天。前端自动续期，不需要用户再次获取配对码；同 key 响应丢失重取窗口 120 秒。
- `POST /v1/setup/recovery/claim`：需本机受控 USB 工具先开启 5 分钟一次性窗口，再用机身 code 恢复管理员。保留家庭数据，撤销所有旧会话。

`/v1/pairings/claim` 兼容原八位临时邀请配对码，新增 expires_at、refresh_token、refresh_expires_at；旧会话保留原到期时间，重新配对才取得续期凭据。退出登录撤销该客户端整条访问/续期链。角色始终从当前账号/档案读取，续期不会恢复已降级的管理员权限。

## 配套实现

Android 网络控制位于 `BoardNetwork.kt`；服务发现使用 `NsdManager`，服务类型 `_family-health._tcp.`，TXT 仅含 terminal_id、api_version。正式服务仍为 HTTPS/WSS 18100，lab 回环 HTTP 18101 不变。服务发现不是认证，客户端仍须用出厂标签核对 TLS 指纹。

首次安装运行后在原加密数据库中生成并保存每盒独立的 code、热点资料及稳定 ID；TLS 使用原 Android Keystore。网络服务启动不再依赖 BLE 授权；蓝牙权限后来就绪可重试初始化。启动 Activity 会启动服务，BOOT_COMPLETED 尝试恢复服务。Android 对全新安装的 stopped 状态、后台启动和固件签名仍有限制，工厂需完成首次启动/权限配置，不能保证普通 APK 安装后无需任何固件配合就自动运行。

出厂导出和恢复使用 `BoardSetupReceiver`，由 Android DUMP 权限保护，不存在匿名 HTTP 开窗接口。调试安装包可通过受控 USB 工具：

```powershell
python scripts/board_setup_usb.py export --serial <明确的ADB序列号> --output <私有标签JSON路径>
python scripts/board_setup_usb.py recovery --serial <明确的ADB序列号>
```

默认包名为正式板端；模拟器加 `--package com.familyhealth.edge.terminal.lab`，必要时用 `--adb` 指定 adb.exe。导出工具不打印秘密，输出私有 JSON 后清除应用内临时明文副本。正式 release 不能用 run-as；需厂商受控工厂工具读取材料并制作标签。标签不是绑定某个家庭 IP，升级不能清除原数据库/Keystore。

## 精简后的契约

正式字段以 [API 文档 2.1](APP_TV_API_REFERENCE_2.1.md) 和 configs/board_openapi.json 为准。保留旧接口字段以兼容已有客户端；新接口不复制无用字段：

- 不要求认领请求传 terminal_id，不另起 initial_code 字段。
- 不返回内部账号追踪字段、请求哈希、任务内部请求/密码或 created_ms。
- Wi-Fi 连接结果不重复 terminal_id，由已保存的初始化状态识别盒子。
- 使用 status + error_code 表示任务，不再叠加 stage；热点恢复状态通过实际 setup/status 判断，不预先返回成功的 ap_restored。
- 仅使用 scan_id、connection_id、command_id、refresh_id 各自标识任务；不混入 setup_id。

返回时间统一 UTC、带 Z，允许毫秒。血糖和体温仍保留 SDK 原值和 vendor_defined；本轮没有猜测单位或改变原健康分析。

## 设备兼容与尚未闭合事项

已有设备接口增加逐设备 connections、自动连接目标及命令选择；同步/断开歧义要求 device_id。SDK 扫描结果关联到本次命令，含名称、ID、RSSI、最后发现时间和绑定成员。刷新计数按成员及设备过滤。换绑/解绑停止目标采集、清理未确认记录；实时数据排队时检查连接代次，防止旧队列跨换绑保存。原 Flutter 桥接保留来源、支持原始记录 value=null，按设备读取 pending。

**R04 并未全部完成。** 当前 vendor-yucheng-sdk2 的 YCBTClient 是进程全局静态入口，公开连接状态/实时回调没有多会话来源。真实 YuchengCollector 仍只能安全维持一个 SDK 会话；第二目标明确返回 CONNECTION_CAPACITY_REACHED，不伪报多表在线，也没有擅自改成轮询。共用设备模型以可声明容量的适配器为边界；双设备测试使用受控适配器验证命令/数据隔离，不能证明厂家 SDK 支持真实并发。要闭合 R04，需要厂家多连接接口或经过验证的独立会话隔离方案及实际手表验证。

Wi-Fi 扫描需要位置权限与系统扫描条件。静默入网要求系统应用或设备所有者身份。固定配置热点使用受权限保护的 Android 系统入口，需固件提供 `NETWORK_SETTINGS`、`NETWORK_STACK`、`TETHER_PRIVILEGED` 和相应系统 API。普通安装 APK 缺少这些权限时返回不可用。当前 AP/STA 并发能力返回 null。已有同名保存网络不能可靠备份口令时明确返回 WIFI_SAVED_NETWORK_CONFLICT，避免覆盖唯一可回退的有效配置。企业认证、WEP 和 64 位十六进制 PSK 不在当前支持范围。

本机验证材料汇总在 `acceptance/headless-api-20261105/verification.json`。R76S 热点可见性、切网后 mDNS、错误口令、掉电/重启、系统开机启动、物理恢复入口及实表重连/并发仍需实物验收，不能据本机通过将产品门禁改成通过。
