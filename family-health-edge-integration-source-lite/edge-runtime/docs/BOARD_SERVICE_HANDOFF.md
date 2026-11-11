> 2026-10-31 统一更新：唯一应用为 `android_app` 原 Flutter 工程，`board-host` 已停用。SDK 多指标、SQLite、HTTPS/WSS 和原 Dart 分析已接入同一应用。当前以 `docs/UNIFIED_BOARD_HANDOFF.md`、`docs/CLEANUP_GUIDE.md` 和 `acceptance/unified-board-20261031/verification.json` 为准；下文旧轻量包/心率候选描述保留作历史。真机、手机/TV 和正式产品门禁未提升。

# 板端 SDK、数据库与接口候选版交付

本轮范围：仅板端。手表由 R76S / RK3576 Android 端独占连接，手机和 TV 暂不修改或对接。当前可验收的纵向数据链路是**心率**；血压、血氧、步数、睡眠、评分、报告与预警没有在这个服务候选版中宣称完成。

## 1. 工程入口

- `android_app/board-core`：共享 Java 业务核心，包括存储、成员/设备归属、确认、授权、分页、趋势、HTTPS 请求和 WSS 事件。
- `android_app/android/app/src/main/kotlin/...`：共享 Android SQLite、Keystore、常驻服务与玉成采集器。
- `android_app/board-host`：轻量原生服务验收包，提供本机管理界面；直接编译上述共享 Android 服务源码，不复制一套业务逻辑。
- `android_app/lib/watch_bridge.dart`、`board_panel.dart`：现有 Flutter 界面到同一原生服务的桥接与管理页面。
- 根目录 `vendor-yucheng-sdk2`：实际引用的 AAR、ARM64 SO 和厂家依赖。
- `configs/board_openapi.json`：当前实现的 1.1.0 接口标准；`board_service_contract.json` 记录范围和验收状态。
- `configs/board_dependency_lock.json`：SDK 文件摘要及直接依赖记录。
- `configs/board_sbom.cdx.json`：已解析的原生宿主运行时与独立 ARM64 库工程清单，22 个组件；不代表完整嵌入依赖许可审查通过。

原生服务包与 Flutter 板端包使用相同 applicationId：`com.familyhealth.edge.terminal`，是同一个板端应用的两种宿主入口，不能当成两个独立采集应用同时使用。本轮优先交付不携带模型权重的原生服务包，便于单独验收 SDK、数据库和接口。已有 ASR/OCR 与模型发布门禁保持原有范围。

## 2. 已实现行为

1. 原生玉成 4.0.11 SDK 初始化、扫描、连接、断开、真实连接状态、心率历史查询和实时心率回调。
2. 单一 SDK 管理器与前台服务；界面关闭不会主动断开手表。已启用服务的设备开机后尝试恢复；断连每 15 秒检查重连，连接状态下每约 60 秒尝试非破坏性历史同步。
3. 成员由板端创建；设备绑定保留生效/结束时间，换绑会清除持续入库授权，历史归属不会自动整体转移。
4. 未确认心率仅保存在内存，最多 1000 条、15 分钟；进程结束会丢弃。明确确认后入库；显式授权后采集的新读数可持续入库，授权前历史仍需单独确认。
5. 采集早于绑定的历史数据，必须明确选择所属成员确认。若已有历史绑定，不能借确认操作改成其他成员。
6. SQLite 中健康数值、成员名称、设备名称和授权内容的 JSON 载荷使用 AES-GCM 加密，密钥由 Android Keystore 保存；索引所需 ID、时间和关系元数据仍存在本地库中。没有用开发测试密钥替代设备密钥。
7. 稳定来源 ID 去重、重复确认重放处理、最新数据查询、游标分页、按上海时区分桶的心率日趋势。趋势为过去 `days × 24` 小时的数据，首尾日期可能不完整；没有读数的日期不补造数值。
8. HTTPS/WSS 监听 18100；TLS 1.2/1.3，设备证书指纹由本机界面显示；接口没有明文 HTTP 回退。
9. 本机发起两分钟配对码、一次性领取、五次失败后失效、管理员会话及撤销。领取的会话默认是家庭管理员，配对码只交给可信客户端；成员范围只读授权的底层行为已测试，产品配对界面选择只读角色留待后续客户端阶段。
10. HTTP 事件游标补查与同一路径 WSS 订阅。事件只发送成员/记录引用；令牌过期或撤销后关闭流。支持最多两条事件订阅。

SDK 只允许一块手表同时处于连接状态。可以登记、绑定多块设备，但不会把它描述为多表同时采集。`sync` 当前只同步心率；不调用厂家删除历史数据接口。

## 3. 构建与本机回归

已验证环境使用 JDK 21、Android SDK / Build Tools 36、Gradle 9.1.0。项目脚本优先使用已缓存的 Gradle 9.1.0；也可以显式传入 Gradle 可执行文件。

在 `android_app` 执行：

```powershell
.\build-board.ps1 -Online
```

完成首次依赖解析后，可不传 `-Online` 使用离线缓存。该脚本构建服务 APK、设备测试 APK，并运行共享业务核心的完整 JUnit 测试。

主要产物：

- `board-host/build/outputs/apk/debug/family-health-board-service-debug.apk`
- `board-host/build/outputs/apk/androidTest/debug/family-health-board-service-debug-androidTest.apk`
- `board-core/build/test-results/test/`、`board-core/build/reports/tests/test/`

共享核心也可使用 `board-core/verify.ps1` 运行。其测试使用临时 SQLite 和临时 TLS 身份；测试密钥不进入 Android APK。

现有 Flutter 界面单独检查：

```powershell
flutter pub get
flutter analyze --no-pub
flutter test --no-pub
```

原生服务验收包不依赖 Flutter 或语音平台包的构建完成。现有 Flutter 板端包仍需要它原有的录音、语音和模型依赖。

本轮 Flutter 分析与测试通过；额外的完整 Flutter 宿主 Kotlin 构建在原有平台依赖解析/构建阶段停止，未记为成功。本轮交付的是上述独立构建通过的原生服务候选 APK。

`acceptance/board-service-20261031/` 已保存候选 APK、测试 APK 与验证记录，供本轮审查使用。重新构建后可运行 `python scripts/record_board_acceptance.py` 更新本机证据快照；此脚本读取已有测试输出，不代替执行测试，也不会把设备验收标记为通过。

## 4. 板端初次操作

当用户可以连接板卡并允许安装后，按以下顺序验收：

1. 安装服务候选 APK，打开“家庭健康板端服务”，授予蓝牙权限并启动常驻服务。
2. 创建真实使用的家庭成员；不预置演示成员或演示读数。
3. 扫描手表，绑定到所选成员，再连接。以 SDK 最终状态为准，命令被接受不代表连接成功。
4. 按需要明确授权持续采集新心率。点击同步历史心率；旧记录选择其真实所属成员后确认保存。
5. 核对本机界面中的已保存心率、采集时间和成员。界面显示的“最新心率”来自数据库查询。
6. 关闭操作界面再打开，验证服务继续运行；重启板子后验证库中数据保留，并确认服务与手表重连结果。

未经确认的内存记录在重启后消失属于既定行为，不得为了恢复它们而绕过确认要求写入持久库。已确认记录才属于本地档案。

## 5. 接口验收

在板端界面读取 HTTPS 地址、证书 SHA-256 和配对码。验收工具会在发送配对码/令牌之前核对证书指纹，不允许关闭指纹核对。

```powershell
python scripts/accept_board_api.py --host 板子IP --pin 板端显示的64位SHA256 --output acceptance/board-api-device-result.json
```

工具会隐藏输入配对码，依次检查无授权拒绝、一次性配对、版本、真实成员、已保存心率与总览一致、事件补查和会话撤销；报告不包含配对码、令牌或原始心率值。该工具只做查询和本次会话配对/撤销，不生成健康记录，也不替用户确认数据。

关键接口：

- `GET /v1/health`：存活探针；不代表 SDK、权限和数据库所有功能已通过真机验收。
- `GET /v1/version`：契约、数据库版本和终端 ID。
- `/v1/members`、`/v1/members/{member_id}`：成员管理。
- `GET /v1/devices`、`GET /v1/devices/status`：设备与 SDK 状态。
- `/v1/devices/{device_id}/binding`、`/capture-authorization`：绑定和明确授权。
- `/v1/device-commands`、`/{command_id}`：异步扫描、连接、断开和心率同步。最近 100 条命令状态位于进程内存；服务重启后旧命令 ID 返回不存在，不假报执行成功。
- `/v1/pending-measurements`、`/{pending_id}/confirm`：待确认记录与入库。
- `/v1/members/{member_id}/measurements`、`/summary`、`/trends`：真实数据查询。
- `GET /v1/events?after=序号`：补查；升级为 WebSocket 时使用 `wss://板子IP:18100/v1/events?after=序号`，握手携带 Bearer 授权。

完整字段、请求方法和限制以 `configs/board_openapi.json` 为准。不存在的业务接口返回错误，不提供假结果。

## 6. 设备测试与尚未执行项目

设备测试 APK 包含两个独立测试：Android Keystore 加密数据重开数据库后可读；Android Keystore 的真实 TLS 私钥完成握手。测试使用独立测试数据库，不删除真实家庭数据库，也不模拟手表采集通过。

设备测试包完成构建，不代表已在设备执行。后续通过用户允许的板卡访问方式安装并运行，记录 instrumentation 输出。没有真实板卡时，不把本机 JVM 测试冒充 Android SQLite/Keystore、BLE、重连、开机恢复或长稳测试。

仍待实际板卡验收：新候选包的 SDK 连接和回调、Android SQLite/Keystore、前台服务/开机恢复、网络与蓝牙中断恢复、60 秒同步、两端之外的局域网访问、资源占用与 24 小时稳定性。用户已验证过原 SDK Demo 能连接读数，这项基础继续承认。

手机和 TV 对接在用户审查本轮产物后再实施。评分、报告、预警、多指标、云端和异地访问不作为这个心率服务候选包的已完成能力。
