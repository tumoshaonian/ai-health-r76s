# 主程序启动后使用 Apifox 手动验收

> 当前 2.0 家庭权限、完整健康数据和统一报告流程请使用 [新版 Apifox 说明](FAMILY_APIFOX_GUIDE.md)。本文其余旧接口示例作历史保留，不再用于 summary/trends/analysis HTTP 路由。

这是同一个 Flutter 主程序的 `lab` 调试变体，复用数据库、确认流程、原分析和业务接口。`board` 变体用于真实 ARM64 板端及玉成 SDK；`lab` 使用独立包名 `com.familyhealth.edge.terminal.lab`、独立数据库，明确标记模拟输入，不连接手表。

## Android Studio 启动

1. 打开 `edge-runtime/android_app`。
2. 顶部运行配置选择 **主程序·模拟器与Apifox**，这是运行 `lib/main.dart` 的 Flutter 配置，使用 `lab` 变体；不要选普通 Dart Command Line。
3. 设备选择 **FamilyHealth_Lab_API35**（64 位 Android 35；数据位于工作区 D 盘 `.build/avd`）。原来的 32 位电视模拟器不用于这个入口。
4. 点击绿色运行按钮。看到“家庭健康终端 · 模拟器验收”后，点击 **启动接口服务（无需手表）**。
5. 在 Android Studio Terminal 执行 `./connect-apifox.ps1`。多个模拟器同时运行时加 `-Serial emulator-5556`，以实际设备号为准。

也可从 Terminal 执行 `flutter run --flavor lab -d emulator-5556`。命令行构建为 `./build-board.ps1 -Flavor lab`；真实板端仍用默认 `./build-board.ps1` 或 `flutter run --flavor board`。两种变体共享同一个应用工程，SDK 平台适配按 source set 分开，避免在电脑上加载 ARM64 厂家库。lab 不生成 release 变体。

## Apifox 配置

导入 `configs/board_lab_openapi.json`，使用基础地址 **http://127.0.0.1:18101**。此开发监听仅绑定模拟器内部回环地址，经 ADB 转发供本机访问；普通板端没有这个 HTTP 监听和测试输入路由，仍使用 HTTPS/WSS 18100。

应用还会启动原 HTTPS 服务，可按既有证书指纹规则另行验证。上面的本地调试地址无需关闭 Apifox 的 TLS 证书检查，因为它属于明确独立的开发回环监听。

按以下顺序手动测试，所有业务请求均使用同一套真实服务逻辑：

1. **GET `/v1/health`**，应返回 200。
2. 在主程序点击 **生成两分钟管理员配对码**。在 Apifox **POST `/v1/pairings/claim`**，JSON 为 `{"code":"界面上的8位配对码"}`，应返回 201。把 `data.token` 设置为 Apifox 的 Bearer Token。配对码一次有效，过期请重新生成。
3. **POST `/v1/members`**，JSON 为 `{"name":"模拟测试成员"}`，记录 `data.member_id`。也可直接查询应用中已建的成员。
4. **POST `/v1/lab/samples`**，JSON 为：

```json
{"metric":"heart_rate","value":72,"source_record_id":"apifox-heart-001"}
```

应返回 202，`data.simulated=true`、`data.source=lab_test_input`。记录 `data.pending_id`。新的测试读数请换 `source_record_id`；需要重试同一读数时显式保留返回的 `measured_at`，避免把不同时间的读数当作同一个来源记录。

5. **GET `/v1/members/{member_id}/measurements`**：此时新读数仍待确认，不应出现在档案里。
6. **POST `/v1/pending-measurements/{pending_id}/confirm`**，JSON 为 `{"confirmed":true,"member_id":"第3步的成员ID"}`。
7. 再次查询测量列表，应能看到已保存的心率，且模拟标记仍保留。
8. **GET `/v1/members/{member_id}/analysis`**：由原健康规则引擎分析，应包含原 `rule_version`、`simulated_input=true`。缺少参考区间会明确提示，不生成虚构评分、诊断或疾病概率。
9. **GET `/v1/events?after=0`** 验证事件补查；Apifox WebSocket 可连接 `ws://127.0.0.1:18101/v1/events?after=0`，握手携带相同 Bearer Token。
10. **DELETE `/v1/sessions/current`** 撤销本次令牌，再查询成员应返回 401。需要继续测试时在应用中重新生成配对码。

端口转发出现连接错误时先确认主程序的服务已经启动，再重新执行 `connect-apifox.ps1`。模拟器重启后应重新启动服务并转发端口。

这些步骤验收的是运行中的 Android 主程序、SQLite、原分析及接口；它们不证明真实手表、R76S 蓝牙、板端保活和硬件稳定性通过。所有模拟记录都属于独立的测试应用。
