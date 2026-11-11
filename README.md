# 家庭健康板端与模型工程

当前板端运行于 R76S / RK3576 Android。手表通过 BLE 连接板端，手机 APP 和 TV 通过板端接口读取家庭数据。

- `family-health-edge-integration-source-lite/edge-runtime/android_app/` 是当前唯一板端应用工程，在 Android Studio 中打开此目录。
- `model/sources/` 与 `model/models/` 保存健康、OCR、语音模型的研发源码、权重和配置。
- `model/edge_runtime/` 保留原模型交付参考工程。当前板端功能在上面的 `android_app/` 中维护。
- 手机和 TV 的活动工程位于工作区根目录的 `FamilyHealthPhone/` 和 `FamilyHealthTV/`，分别维护。

板端构建还依赖工作区根目录的 `vendor-yucheng-sdk2/`。当前 Gradle 按现有目录层级查找 SDK，移动工程后需要同步调整引用。

接口定义见 `family-health-edge-integration-source-lite/edge-runtime/configs/board_openapi.json`，目录说明见该工程的 `docs/CLEANUP_GUIDE.md`。

2026-11-11 已清理旧 Python/Linux 运行工程及配套历史工具。可恢复备份位于工作区 `.build/backups/edge-cleanup-20261111/`，在本仓库目录外。模型源码、权重、Android 业务代码和已有验收记录均保留。
