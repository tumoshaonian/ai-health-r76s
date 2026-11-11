# BLOCKERS

## B-001 参考文档缺失

- 状态：OPEN
- 缺失文件：`docs/reference/ai算法开发方案_V4(1).docx`、`docs/reference/模型训练报告(1).docx`
- 影响：无法完成其他团队参考文档的内容审计。
- 不影响：项目初始化、许可规范、NHANES 工程基线。
- 解除条件：原始 DOCX 到位并完成逐项审阅；不得用转述或臆测替代。

## B-002 正式产品数据与商业权利证据缺失

- 状态：BLOCKING_PRODUCT_TRAINING
- 当前事实：已有两份中国公开 CC0 工程数据和 DM/HT 候选，但没有把公开许可转化为本产品训练、衍生权重、分发、持续迭代范围的具名法务/产品批准；Heart/Stroke 正式数据仍缺失。
- 影响：禁止 Phase B 正式训练，禁止宣称产品模型完成。
- 解除条件：`docs/compliance/data_rights_evidence/` 中真实证据齐备，法务负责人签署，且数据质量门禁通过。
- 机器条件：`scripts/verify_product_data_receipt.py`、`scripts/validate_product_data.py`、`scripts/analyze_product_sample_size.py` 和 `scripts/check_product_phase_readiness.py` 均须以真实文件返回 0；每个 dataset ID 必须由具体权利证据覆盖，质量与样本量分析须具名批准并绑定当前文件 hash，模板和软件测试夹具不计。
- 已准备入口：简单基线、候选完整性、P1/P2、正式选模、产品 ONNX、候选 API、上线前验证、RK3568 实机门禁、最终验收、原子发布和正式 release API；当前均实测退出码2，且没有创建产品 checkpoint、部署候选、RKNN、实机、release 或正式API证据。任一上游数据、配置、批准、报告或模型 hash 变化都会拒绝。

## B-003 独立外部/时间外验证数据缺失

- 状态：BLOCKING_FINAL_ACCEPTANCE
- 当前事实：DM 已有同一研究内 site 5 地理留出；HT 只有杭州单地区开发划分，不能视作独立地区/机构验证。
- 影响：当前公开工程候选不能完成四任务最终上线验收。
- 解除条件：独立中心或时间外样本及相应授权到位。

## B-004 医学与伦理复核未完成

- 状态：BLOCKING_FINAL_ACCEPTANCE
- 影响：标签定义、错误案例、产品文案和预期用途不能被视为已获专业确认。
- 解除条件：具名责任角色完成签署，证据归档。

## B-005 RK3568 实机缺失

- 状态：OPEN
- 影响：不得生成虚假 `.rknn` 或宣称板端实测。DM/HT 表格模型走 ARM64 CPU ONNX Runtime，不把“不适用 RKNN”冒充“已完成真机验收”。
- 已完成的允许工作：转换脚本、工程校准集生成、板端测试脚本；NHANES 工程校准 metadata 明确标记非产品用途。
- 尚未执行：RKNN Toolkit2 转换和 RK3568 实机测试；项目中没有 `.rknn`。
- 已准备机器验收：要求四任务真实 RKNNLite2 实测、具名批准阈值、模型/证据 SHA256、至少1000样本、误差/延迟/内存/温度/连续运行/缺失场景；当前入口按设计退出码2。
