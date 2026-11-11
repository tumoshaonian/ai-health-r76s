# 工程目录与清理记录

更新于 2026-11-11。

## 当前保留的功能

唯一 Android 工程为 `android_app/`，原 SDK、Flutter 分析和页面、语音资产、数据库、家庭管理、HTTPS/WSS 接口均保留。

当前源码位于 `android_app/lib/`、`android_app/android/`、`android_app/board-core/src/`。模型和许可资源位于 `android_app/assets/`。这些内容与本轮清理前逐文件校验。

`configs/`、当前 `scripts/`、`docs/`、`firmware/`、`sbom/`、已有 `acceptance/` 和 `deliverables/` 保留。`tests/` 保留安装、设备属性和资产校验测试。Android 工程内部的测试完整保留。

模型研发源码和权重位于工作区 `-/model/`，本轮保持原样。手机、TV 和玉成 SDK 位于工作区根目录，各自保持原样。

## 从活动目录移出的内容

旧 Python 服务、规则参考实现、存储和集成实现，旧 Linux systemd 部署、打包升级、仿真、模型对照工具及配套历史脚本和测试已经移出。旧 `board-host/` 中残留的 IDE 目录、过时 SDK/周末交接说明和失去模型分片输入的旧恢复工具也已移出。

历史执行和研究工具已随依赖成套备份。当前 `scripts/` 中保留接口验收、OpenAPI 生成、SBOM、安装和资产核对相关工具。原始验收记录保持历史快照，其中路径不代表文件仍在活动目录中。

## 备份与恢复

备份位于工作区 `.build/backups/edge-cleanup-20261111/`，在 `-` 仓库目录外。

- `legacy-source.zip` 保存本轮移出的文件，压缩包内路径相对于工作区根目录。
- `manifest.json` 保存删除目标、文件 SHA-256 和保留源码及模型的校验基线。
- `deleted-targets.json` 保存实际删除目标。
- `verification.json` 保存清理后的校验结果。

需要恢复旧工具时，将压缩包解压到工作区根目录。压缩包也可移动到长期备份位置保存。

`build/`、`.dart_tool/` 等为可再生成目录，开发和测试会重新创建。`.git/`、Gradle Wrapper、源码、依赖锁、模型权重、许可和设备数据均不作为缓存清除。
