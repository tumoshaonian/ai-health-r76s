# 家庭健康三模型工程交付包

交付目标：由接手同事在 RK3576、Android 14、`arm64-v8a` 环境继续构建、运行和真机验收。

## 包含内容

- `sources/health/`：健康风险工程源码、配置、测试与依赖声明。
- `models/health/`：健康规则及 ONNX 工程候选。健康输出仅用于非诊断提示，不能替代医疗诊断。
- `sources/ocr/`：OCR 工程源码、配置、测试与依赖声明。
- `models/ocr/cpu_ppocrv5/`：当前 PP-OCRv5 CPU 工程模型。
- `models/ocr/rknn_research_candidate/`：历史 PP-OCRv4 RKNN 工程候选，仅供 RK3576 适配比较。
- `sources/asr/`：ASR V2/V3 工程源码、配置、测试与第三方声明。
- `edge_runtime/android_app/`：Android Flutter 端侧工程；ASR ONNX 权重、词表及许可文件已位于 `assets/asr/`。
- `models/asr/rknn_research_candidate/`：历史 Zipformer RKNN 工程候选，仅供 RK3576 适配比较。
- `edge_runtime/`：手机到端侧协议、三模型路由、运行时适配代码、测试和 Android 迁移文档。

## 接手顺序

1. 下载并解压本 Release 的 ZIP。
2. 先运行 `SHA256SUMS.txt` 校验全部文件。
3. 阅读 `edge_runtime/RK3576_PHONE_WATCH_INTEGRATION_LOOP.md`、`edge_runtime/ANDROID_EDGE_PRODUCTION_LOOP.md` 和 `edge_runtime/BLOCKERS.md`。
4. 在 Android 14 / RK3576 上记录 `adb shell getprop`、ABI、RKNPU 驱动和 RKNN Runtime 版本。
5. 优先构建 `edge_runtime/android_app/`，验证健康规则与 ASR；OCR Android Runtime 仍需接手方完成接入。
6. 对历史 `.rknn` 文件重新确认 RK3576 目标平台兼容性，不得用旧 RK3566/RK3568 结果代替 RK3576 真机验证。
7. 使用固定输入分别保存健康、OCR、ASR 的原始输出、耗时、内存、温度和错误日志。

## 真实状态

- 这是源码和权重的工程交付，不是已经通过 RK3576 真机验收的正式产品 Release。
- ASR 已进入 Android 工程并通过本地主机测试，但尚无 RK3576 真机执行证据。
- 健康 V1 以非诊断规则为正式输出；ONNX 模型仅作 shadow/工程候选。
- OCR CPU 模型与历史 RKNN 候选已交付，但 Android OCR Runtime 尚未完成。
- OCR/ASR 结果必须由用户确认后才能写入健康档案。
- 不包含训练数据、真实健康数据、语音或体检报告。

## 公开仓库提醒

本交付包位于公开仓库。第三方模型和运行库的再分发、商业使用及 NOTICE 义务仍需接手团队在正式上线前完成法务复核；当前交付不代表商业授权已通过。
