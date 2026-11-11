# 家庭健康 Android 板端

当前唯一应用工程为 `android_app/`，目标为 R76S / RK3576 Android ARM64。

手表通过玉成 SDK 连接板端，板端保存家庭数据并提供 HTTPS/WSS 服务，手机 APP 和 TV 访问同一服务。

## 构建和测试

在 Android Studio 中以 Flutter 项目打开 `android_app/`。实际应用模块为 `android_app/android/app`，共享业务库为 `android_app/board-core`。

在 `android_app/` 执行 `flutter pub get`，执行 `./build-board.ps1 -Online` 构建工程候选包。SDK、JDK 和 Android SDK 需按脚本要求准备。

`board` 变体面向 ARM64 板卡，HTTPS 服务端口为 18100。`lab` 变体面向 x86_64 模拟器，在 `android_app/` 执行 `./connect-apifox.ps1` 后可通过本机 HTTP 18101 测试。

- `android_app/test/` 保存 Flutter 测试。
- `android_app/board-core/src/test/` 保存数据库、认证、接口等核心测试。
- `android_app/android/app/src/androidTest/` 保存设备测试。
- 顶层 `tests/` 保留安装、设备属性和资产校验工具测试。

## 目录和接口

- `configs/` 保存接口定义、SDK 依赖锁和分析配置。部分配置为历史模型研究资料。
- `scripts/` 保留当前接口验收、接口文档生成、安装和校验工具。
- `docs/` 保存接口文档、实现说明和历史记录。
- `acceptance/`、`deliverables/` 保存已有验收证据和交付资料。
- `firmware/` 保存固件权限集成材料。
- `sbom/` 保存第三方组件清单。

当前接口定义为 `configs/board_openapi.json`，本机调试定义为 `configs/board_lab_openapi.json`。接口说明见 `docs/APP_TV_API_REFERENCE_2.1.md`。

2026-11-11 已将旧 Python/Linux 服务、仿真、升级和相关脚本测试从此目录移出。恢复位置、范围和保留项见 `docs/CLEANUP_GUIDE.md`。旧 LOOP 文档作为历史记录保留，其中旧路径不再作为当前执行入口。
