# 家庭健康语音转文字 V2

这是一个 Windows 本地离线的家庭健康语音录入程序。主运行时已从较大的 FunASR/PyTorch 方案迁移到 **Sherpa-ONNX + X-ASR 960 ms INT8**，只使用 CPU，不依赖 CUDA、PyTorch、FunASR 或 ModelScope。

完整流程：

```text
麦克风 -> 流式 partial/final -> 健康字段提取 -> 人工确认/修改/丢弃 -> SQLite
```

## 快速开始

```text
1. 双击 scripts\setup_windows.bat
2. 双击 scripts\start_desktop.bat
```

本机 API：

```text
双击 scripts\start_api.bat
GET http://127.0.0.1:6006/health
ws://127.0.0.1:6006/ws/asr
```

桌面和 API 默认不保存麦克风音频，也不上传网络。健康记录只有在界面中点击“确认存入”后才写入 `data/health_records.db`；修改、丢弃、取消和闲聊不会自动入库。

## 当前实现

- ASR：`sherpa-onnx 1.13.4`，X-ASR 中英流式 Zipformer Transducer。
- 模型：960 ms streaming，INT8 encoder/joiner，运行文件约 161.5 MiB。
- 字段：归属人、日期、血压、血糖、心率、体温、体重、身高。
- 存储：参数化 SQLite，确认后写入。
- UI：Tk 桌面确认面板；字段和值可修改，并显示置信度与异常提示。
- API：FastAPI/WebSocket，只允许绑定 `127.0.0.1`。

## 验收摘要

- MED-CH：60 条真实公开音频，537.651 秒，CER `0.07773009`，失败/空结果 `0/0`。
- 性能：P95 RTF `0.080084`，评测后工作集约 `299.844 MiB`。
- 流式：三句连续会话、partial/final、50 次生命周期、实际麦克风和本机 WebSocket 均通过。
- 提取：30/30 固定样例正确，5 条闲聊误提取为 0。
- 自动测试：46 项通过。

机器报告见 `reports/v2_delivery_verification.json`。MED-CH 实体召回为 `0.25`，说明专有医学词仍是当前弱项，不能只看总体 CER。

## 数据和边界

- `data/eval/gigaspeechbench_med_ch/`：保留的 60 条 MED-CH 评测片段，共约 18.22 MiB；完整 1.11 GB 音频包未保留。
- `data/eval/family_health_prompts.jsonl`：三位参与者各 20 条的真人录音清单，仅有文字提示，不包含合成音频。
- 三人 60 条家庭现场录音仍需真实参与者采集，不能用公开讲座或 TTS 冒充。
- 目标 x86_64 Linux 4 GB 盒子尚未到手；当前结论是 Windows CPU 预检通过，Linux 真机待验。
- GigaSpeechBench MED-CH 的商业使用条款需人工复核，本项目只将其用于研发评估。

## 精简交付

旧 FunASR 模型、checkpoint、导出文件、训练环境和历史训练报告已退出交付。当前目录只保留 Sherpa V2 运行、评估和验收所需内容；如未来需要旧训练流程，应从独立备份重新取得，而不是从本交付包恢复。

## 验证

```powershell
.\.venv-sherpa\Scripts\python.exe -m pytest -q
.\.venv-sherpa\Scripts\python.exe scripts\verify_delivery.py
```

使用说明见 `USER_GUIDE.md`，协议见 `API.md`，迁移与外部待办见 `FINAL_ACCEPTANCE_REPORT.md`。
