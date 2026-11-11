# RK3568 转换与实机验收计划

当前无实机，状态：`BLOCKED_HARDWARE`。

数据与正式模型到位后：

1. 固定 ONNX、预处理、校准参数和输入顺序；
2. 从独立、获授权的真实 Calibration 子集生成代表性输入（不提交原始数据）；
3. 在批准的 RKNN Toolkit 版本中转换并记录版本、命令、量化配置和 hash；
4. 在 RK3568 实机运行与 ONNX Runtime 同一 Test 样本；
5. 报告数值误差、延迟、内存、温度和连续运行稳定性；
6. 按任务和缺失场景检查差异，失败则不交付。

不得用随机数据伪装校准集，不得在无实机时生成或验收 `.rknn`。

## 已准备的工程入口

- `scripts/prepare_rknn_calibration.py`：从 NHANES 工程 Test 生成不含人物标识的真实张量，metadata 强制标记非产品用途。
- `scripts/convert_onnx_to_rknn.py`：只有安装受控 RKNN Toolkit2 后才转换；正式输出同时原子写入版本、量化配置和文件 hash 的 `.conversion.json`，失败时删除不完整输出。
- `scripts/test_rknn_device.py`：只有 RKNN Lite2 和真实 RK3568 可用时才记录实测对齐。
- `scripts/aggregate_rk3568_validation.py`：只读汇总四任务实机证据，并在全部阈值、模型和 hash 复验通过后原子生成标准验证报告。

当前只运行校准集生成；转换和实机脚本未运行，状态仍为 `BLOCKED_HARDWARE`。
