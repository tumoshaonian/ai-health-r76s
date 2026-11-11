# V2 许可与使用边界

## Sherpa-ONNX 与 X-ASR

- Runtime：`https://github.com/k2-fsa/sherpa-onnx`。
- 模型上游：`https://github.com/Gilgamesh-J/X-ASR`。
- 使用模型：`sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05`。
- 下载：k2-fsa/sherpa-onnx 官方 Release。
- 上游仓库标注：Apache-2.0。

本项目已记录下载 URL、归档 SHA256 和运行文件 SHA256，见 `models/sherpa/model_manifest.json`。商业发布前仍应由负责人复核当时的仓库许可、模型权重条款和 NOTICE 要求。

## GigaSpeechBench MED-CH

- 来源：`speechcolab/GigaSpeechBench`。
- 子集：`Vertical-Domain/data/MED-CH`。
- 当前仓库缺少足够完整的 dataset card/license 元数据。
- 本项目只将 60 条片段用于研发评估，不声明可商用，不用于训练，也不重新发布完整数据包。

## 已退出交付的历史成果

旧 THCHS-30/FunASR 模型、衍生权重和历史训练报告已退出本交付，因此不构成 V2 运行依赖或随包发布内容。V2 主运行时不加载 FunASR/PyTorch。

## 真人家庭数据

家庭成员录音、转写、姓名/称谓和健康测量值均按敏感数据处理：

- 采集前获得明确同意；
- 默认本地保存到 `data/private/`，不上传；
- 不提交到代码仓库；
- 明确保留期限和删除责任人；
- 不将识别或提取结果解释为医疗诊断。
