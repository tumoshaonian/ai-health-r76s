> 2026-11-05 当前候选为接口 2.1：新增无屏初始化、Wi-Fi 任务、会话续期与恢复。完整接口见 [API 2.1](APP_TV_API_REFERENCE_2.1.md)，实施限制见 [实施说明](HEADLESS_IMPLEMENTATION_20261105.md)。 原 2.0 说明保留作兼容背景。

# 家庭接口 2.0 交付说明

日期：2026-11-01。应用版本 `2.0.0-family-candidate+4`，接口 `2.0.0`，数据库 schema 2。本轮是在原工程上重构板端服务，手机/TV 业务代码未对接。

## 这次完成的内容

唯一工程仍是 `android_app`。原 Flutter 界面、玉成 SDK、Android 前台服务、加密 SQLite 和原 Dart 健康规则共用一条链路，不新增独立服务器。

1. **家庭和权限**：固定家庭 ID，账号与可选健康档案分开；普通成员查看全家，管理员管理档案和权限。管理员不限人数，保护最后一位管理员。升级迁移原会话，已有 Token 的角色实时生效。邀请单次、两分钟，降级签发人使待兑换邀请失效，不能通过旧邀请恢复已撤销角色。
2. **完整档案与病史**：姓名、关系、性别、年龄、生日、身高、体重、血型、联系方式及病史条目。局部修改不覆盖省略字段。病史摘要和条目共用数据源；归档成员保留历史并终止其绑定、采集授权和账号访问。
3. **SDK 数据到客户端**：POST refresh 实际调用板端唯一 SDK 采集器，异步轮询；确认/明确持续授权后保存，再通过 measurements 返回完整数据。保留每条 SDK 记录的扩展字段，合并重复回调而不丢字段。未知指标、单位或时间戳明确标识，不编造标准读数。
4. **统一报告与建议**：POST reports 读取同一数据库并调用原 Dart 规则，固定快照入库；GET 查询历史和详情，不重新计算。报告、建议和规则预警同源；保存与事件在同一事务中，失败整笔回滚。报告支持类型、时间范围、最新和分页查询。
5. **必要的设备与设置接口**：设备命名、真实 Android/网络/存储/数据库状态，按成员保存阈值，报告预警的查询及已读/忽略留痕。原设备命令、绑定、采集授权、确认、HTTPS/WSS 和事件保留。

正式契约 **33 个路径、41 项操作**；lab 额外一项模拟输入，共 **34 个路径、42 项操作**。旧 `/v1/members/{id}/summary`、`/trends`、`/analysis` HTTP 路由已删除；板端管理页也使用统一报告流程。

完整接口以 [正式 OpenAPI](../configs/board_openapi.json) / [模拟器 OpenAPI](../configs/board_lab_openapi.json) 为准。首次查询不要传 cursor，之后只使用响应 next_cursor。Token 输入、成员 ID、SDK 刷新、确认和报告操作见 [Apifox 逐步说明](FAMILY_APIFOX_GUIDE.md)。

## SDK 与分析能力的实际边界

已接入十类历史请求：heart、sport、sleep、blood、combined、blood_oxygen、temperature、comprehensive、sport_mode、body，及已有实时回调。SDK 读取串行执行，每类超时 45 秒，最长约 465 秒；支持并发刷新合并、实际命令状态、部分失败、断连、重启中断、待确认及确认完成状态。确认超时/丢弃不会伪装成同步成功。

这表示工程代码接入这些 SDK 调用，不表示当前手表一定支持十类数据。厂家回调结构、设备能力、时间戳和单位仍需实物核验。板端 SDK 包来自原 `vendor-yucheng-sdk2`，没有替换；lab 不打包实际蓝牙 SDK，不伪造同步成功。

原 `health_rules.dart` 的算法保持原摘要值，仍是可解释规则。当前支持的分析指标是心率和收缩/舒张压；其他健康字段照常保存/返回并明确列为未参与分析。报告保留档案、病史和阈值快照，但当前规则没有把年龄、性别和病史作为判断因子。没有经过确认的综合评分能力，所以 `overall_score=null`。本轮没有新增医学模型、诊断或疾病概率。

预警在生成报告时产生并去重；当前没有新增定时报告/持续分析调度。APP/TV 后续调用生成接口，再查询报告和预警，不应假定每次采集都会自动生成新报告。

## 验收结果

- 核心 JVM **60/60**：真实 SQLite、迁移、权限、SDK 字段/时间戳/去重、刷新状态与并发、报告事务/快照、预警及原 TLS/WSS 回归。
- Flutter **24/24**，静态分析 **0 问题**：保留原规则、语音及页面回归，补成员阈值接入原分析的验证。
- Android API35 x86_64 模拟器 **6/6**：实际 Android SQLite、Keystore、HTTPS/WSS，以及无 Activity 的原 Dart 报告分析。
- 运行中主程序的真实 HTTP **53/53**：完整档案、全家只读、即时升降权、五类模拟数据确认、分页、报告生成/存档/不可变、预警去重和共享处理、lab 诚实拒绝 BLE、原路由移除和归档权限。
- 升级未卸载或清库，原 **4 位成员、58 条记录**及家庭 ID 保留。模拟验收另外新增一位明确标记的测试成员及五条模拟记录，可直接查询；fixture ID 在 `live-api-checks.json`。另一个用于归档测试的成员已归档。
- board/lab 主包和测试包构建成功；主包 APK v2 调试签名、ARM64/x86_64 分离、实际 SDK 仅在 board 打包、五个原 ASR 资产摘要均复核。两份运行时 SBOM 已更新，许可审核未借此标记完成。

完整证据和 SHA-256：[verification.json](../acceptance/family-api-20261101/verification.json)。原测试运行器默认扫描整个 Flutter APK 曾触发 Android 启动 ANR，原失败日志保留；已通过 `test-device.ps1` 显式指定测试类，最终六项全部通过。不要用默认无类名的旧 instrumentation 命令重复该问题。

## 运行和安装

Android Studio 打开 `android_app`，不是 `board-core` 或 `android` 子目录。模拟器运行配置选「主程序·模拟器与Apifox」。本轮的 lab 包已覆盖安装到当前 `emulator-5554`，原数据保留；若重建 AVD 或卸载应用会丢掉它的私有数据库。

固定交付文件位于 `acceptance/family-api-20261101/`：

- `family-health-lab-debug.apk`：电脑 Android x86_64 模拟器，HTTP 18101，仅本机端口转发。
- `family-health-board-debug.apk`：R76S Android ARM64 板端，原 Flutter 主程序 + SDK + 数据库 + HTTPS/WSS 18100。部署板子只安装此主包，不需要 Python 后台或另一个 board-host 包。
- 对应的 `*-debug-androidTest.apk` 仅用于六项原生测试，日常运行不用安装。

构建可在 `android_app` 执行 `./build-board.ps1 -Flavor lab` 或 `./build-board.ps1 -Flavor board`；已缓存依赖可离线运行。设备测试安装主包及 androidTest 包后执行 `./test-device.ps1 -Flavor lab -Serial emulator-5554`。端口转发执行 `./connect-apifox.ps1`。

本轮验收为工程候选版，仍缺 **R76S + 实物手表** 对本次包的连接/重连、十类数据实际支持、后台保活、重启与长稳验证。没有把模拟器结果当成硬件或正式发布通过。手机/TV、云端、OCR、模型替换和收费/短信等不在本次完成范围。
