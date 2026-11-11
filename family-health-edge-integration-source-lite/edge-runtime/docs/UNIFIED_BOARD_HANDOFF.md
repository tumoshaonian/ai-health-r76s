# 统一板端工程交付说明

> 本文保留 2026-10-31 的统一工程历史。当前接口、SDK 十类历史请求和验收以 [2026-11-01 家庭接口 2.0 交付](FAMILY_API_HANDOFF.md) 为准；旧 summary/trends/analysis HTTP 路由已移除。

日期：2026-10-31；当前接口版本：1.2.0；应用版本：1.2.0-unified-candidate+3。

## 唯一应用入口

在 Android Studio 中以 Flutter 项目打开 `edge-runtime/android_app`。Android 应用模块只有 `android_app/android/app`；`android_app/board-core` 是它引用的业务库，不是第二个服务器或第二个应用。

`android_app/board-host` 已停用并按用户授权删除。原生管理页面不再作为另一套需要维护的界面。设备测试已迁入 `android_app/android/app/src/androidTest`。原轻量候选 APK 仅保留为历史证据。

现在只维护一条活动链路：玉成 SDK → Android 前台服务 → 同一成员/设备归属和确认流程 → 同一 SQLite → 原 Flutter 页面及 HTTPS/WSS。分析接口读取这份数据库，调用原 Dart 健康规则；保留原语音入口和语音模型资产。

## 代码职责

- `android_app/lib/main.dart`：原 Flutter 应用入口、原手表/语音界面，以及后台分析 Dart 入口 `boardAnalysisMain`。
- `android_app/lib/health_rules.dart`：原健康分析引擎。规则算法未另写 Java/Kotlin 副本，也没有更换模型。
- `android_app/lib/board_analysis.dart`：把已确认成员记录转换为原引擎输入。每个指标只取最新值及最多 365 条历史；不支持的指标明确列出，不推断为正常。没有参考区间时继续保留原引擎的缺失提示。
- `android_app/lib/board_panel.dart`：原应用内统一管理页面；查看数据、成员绑定、确认、授权、配对和分析均使用同一后台。
- `android_app/lib/watch_bridge.dart`：原 Flutter 手表接口，现在调用同一个 Android 服务；多指标不会全部标为心率。
- `android_app/android/app/src/board/kotlin/com/familyhealth/edge/terminal/YuchengCollector.kt`：唯一真实 SDK 连接管理者，按顺序读取五类历史。`src/board/.../CollectorFactory.kt` 负责装配；`src/lab/.../CollectorFactory.kt` 只提供明确标记的模拟器状态，拒绝 BLE 操作。
- `android_app/android/app/src/main/kotlin/com/familyhealth/edge/family_health_edge_android/BoardService.kt`、同目录 `DartAnalysis.kt`：共享后台生命周期和原 Dart 分析引擎的常驻工作实例。分析工作实例由服务拥有，页面关闭不主动销毁它；无 Activity 的原规则分析已在 Android 模拟器执行，真实板端保活仍待验收。
- 同一 `src/main/kotlin/.../family_health_edge_android` 目录的 `AndroidSql.kt`、`BoardKeys.kt`、`BoardHttps.kt`：共享 Android 数据库、设备密钥和 HTTPS 适配。
- `android_app/board-core/src/main`：唯一活动的 SDK 字段规范化、确认、归属、存储、认证和接口业务核心。`HeartSample` 仅为旧心率调用的兼容构造器，字段转换委托同一个 `WatchSample`，没有第二套映射逻辑。

根目录的 Python 规则与参考服务留作历史/工程对照，不作为此 Android 应用的另一个部署服务，也不要求同时维护两套活动分析算法。修改当前 Android 健康规则时，以 `lib/health_rules.dart` 为唯一活动实现。

## SDK 能力与数据边界

复用项目中的玉成 4.0.11 SDK。同步覆盖原适配的心率、运动、睡眠、血压、组合数据五类；单次同步可能耗时数分钟，类型失败会记录在命令的 `failed_history_types` 并返回部分失败，不把不支持的命令或失败伪报成功。只连接一块手表，历史不删除。

字段依据项目内厂家《Android SDK文档 1.1.1》：

- 心率 `heartValue / heartStartTime`；血压 `bloodSBP / bloodDBP / bloodStartTime`。
- 运动 `sportStep / sportDistance / sportCalorie / sportStartTime / sportEndTime`。
- 睡眠 `deepSleepTotal / lightSleepTotal / rapidEyeMovementTotal / startTime / endTime`，时长按文档秒保留。
- 组合数据按 `startTime` 和厂家对应字段保存，零值按厂家约定忽略。温度拆分原始整数/小数部分，原始血糖单独标为 `blood_glucose_vendor`，不擅自换成空腹血糖。
- 距离、热量、HRV 和尚未核实换算的字段使用 `vendor_defined` 单位；具体设备型号、固件、支持能力和换算仍待真机确认。

所有指标使用相同成员归属和确认/明确授权。运动、睡眠按整个区间判断持续采集授权，不能因为结束时间在授权之后就自动保存此前的整段历史。跨绑定区间数据需要明确确认所属成员。旧数据库的表结构保持兼容，无清库迁移。

## 分析与接口

`GET /v1/members/{member_id}/analysis` 对已确认的数据库记录调用原 Dart 引擎；与页面的“分析所选成员的已保存数据”使用同一个入口。原规则当前覆盖采集数据中的心率和收缩压/舒张压；步数等未覆盖指标返回 `unsupported_metrics`。无可分析数据明确返回 `no_supported_measurements`。

未初始化、繁忙或超时返回 503；引擎拒绝输入返回 422。没有另造评分、诊断或疾病概率。模型、产品和硬件门禁继续保留。

测量查询支持 `metric` 过滤；总览新增 `latest_by_metric`。日趋势当前仍是心率趋势，不把混合单位相加。接口完整定义见 `../configs/board_openapi.json`，20 个路径、24 个 HTTP 操作，含事件 WSS 升级约定。

## 构建与验收

在 `android_app` 执行：

```powershell
flutter pub get
.\build-board.ps1 -Online
```

首次依赖齐全后可不加 `-Online`。脚本统一构建原 Android 应用、Android 设备测试包并运行共享核心测试。工具链为 JDK 21、Gradle 9.1、Android SDK/Build Tools 36。项目级 Gradle 内存降至 2 GiB、最多两个 worker，避免本机默认 8 GiB 配置导致内存不足；没有改动全局 IDE 设置。

本机为解决 Gradle 下载停滞，使用工作区 `.build/flutter-maven` 缓存官方同版本 ARM64 Flutter 引擎原始产物；下载长度、ZIP 和 `libflutter.so` 摘要已与已安装 SDK 核对。该缓存是可再生成的构建输入，不是自制 Flutter 引擎或项目业务代码，普通在线环境可以从官方仓库解析相同依赖。

ASR 缺失的三个 ONNX 文件已从原交付包恢复并按 `assets/asr_candidate.json` 的大小和 SHA-256 核对，构建后的 APK 再次核对资产。此动作不代表实际语音识别已在 Android 执行。

标准输出位于 `android_app/build/app/outputs/apk/`。本轮交付副本、签名、测试结果与代码摘要统一保存在 `../acceptance/unified-board-20261031/`。`scripts/record_board_acceptance.py` 读取真实构建和测试输出后生成证据，不代替运行测试。

以上 `unified-board-20261031` 和 `record_board_acceptance.py` 是添加变体前的历史候选记录。当前按下文双变体路径构建，使用 `scripts/record_lab_acceptance.py` 绑定本轮证据，不覆盖历史记录。

最终本机结果：核心 JUnit 25/25、Flutter 全量 21/21、Flutter analyze 零问题；原工程应用及设备测试 APK 构建成功；仅 ARM64，v2 调试签名校验通过；APK 内五份 ASR 模型/词表资产全部按既有清单复核。运行时工程清单包含 82 个组件，许可审查没有因此自动通过。

交付文件为 [统一 APK](../acceptance/unified-board-20261031/family-health-unified-debug.apk)、[设备测试 APK](../acceptance/unified-board-20261031/family-health-unified-debug-androidTest.apk)和[机器验收记录](../acceptance/unified-board-20261031/verification.json)。主包 241,551,093 字节，SHA-256 为 `b2e6e5ba89f77e53c68875a05cf5dd508b0de0685d8fb7fbc03c7a8a1388a41f`。体积包含原 ASR 模型和运行库，不能再与旧轻量服务包的大小等同。

上述 25/21、设备执行数为零是前次候选状态。当前结果见下文；BLE、板端后台/开机恢复、实际语音/局域网和稳定性都仍需 R76S 设备验收。手机和 TV 本轮不修改或对接。

## 无硬件启动主程序与 Apifox（本轮更新）

仍只维护 `android_app` 这一个工程。新增 `board`、`lab` 两种构建变体，`board` 打包 ARM64 玉成 SDK，`lab` 仅为 x86_64 Debug，独立包名 `com.familyhealth.edge.terminal.lab`，不加载厂家 ARM64 库；健康规则、服务、数据库和接口业务代码共享。

Android Studio 选择“主程序·模拟器与Apifox”，启动 `FamilyHealth_Lab_API35`，在界面点击“启动接口服务（无需手表）”，执行 `./connect-apifox.ps1`。Apifox 导入 `configs/board_lab_openapi.json`，地址 `http://127.0.0.1:18101`。此监听仅绑定模拟器回环地址，经 ADB 转发到电脑；普通 `board` 不启用该监听和 `/v1/lab/samples`。详细请求顺序见 [LAB_APIFOX_GUIDE.md](LAB_APIFOX_GUIDE.md)。

模拟输入仍经过待确认、成员选择和加密 SQLite 保存，记录保留 `source=lab_test_input`、`simulated=true`，分析返回 `simulated_input=true`。真实 SDK 输入保持 `yucheng_sdk`。lab 使用 dataSync 前台服务，须手动启动，不开机自启；它受 Android 调试服务生命周期限制。

构建命令：真实板端 `./build-board.ps1`；模拟器 `./build-board.ps1 -Flavor lab`。输出分别是 `build/app/outputs/apk/board/debug/app-board-debug.apk` 和 `build/app/outputs/apk/lab/debug/app-lab-debug.apk`。本轮交付副本、签名及证据放在 `acceptance/emulator-lab-20261031/`。

实际结果：共享核心 28/28、Flutter 23/23、analyze 零问题；Android API35 x86_64 模拟器 4/4（SQLite/Keystore 持久化、直接 Keystore TLS 握手、固定指纹 HTTPS、无 Activity 的原规则分析）；运行中的主程序实际 HTTP 流程 13/13（健康检查、权限、配对、建成员、模拟输入待确认、确认前不可查询、确认保存、查询、原分析、事件补查、注销及失效校验）。不把模拟器结果算作 R76S 或手表通过。

首次执行 Android 设备测试时修复了两个共享平台问题：SQLite 查询现在按真实类型绑定 nullable 参数；Keystore 的 RSA HTTPS 密钥现在允许 Android TLS provider 所需操作。HTTPS 使用新别名 `family-health-https-v2`，旧安装升级后证书指纹会改变，客户端需要核对新指纹后重新配对；记录加密仍使用原 AES 别名 `family-health-records-v1`，不清除既有数据库。

## 目录清理

详见 [CLEANUP_GUIDE.md](CLEANUP_GUIDE.md)。用户授权后已清理停用入口和可再生成产物，释放约 2.88 GB；活动源码、模型、交付包和验收证据保留。历史 Python 及旧手机工程仍保留待差异归档。清理前已另存原始 JUnit XML 与 APK 清单，清理后进行了文件摘要核对。
