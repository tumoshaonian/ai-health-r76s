# 家庭健康管理终端健康评估模型：上线版 Codex Goal Loop

## 0. 项目事实

这是一个从零开始的新项目：

- 没有现成代码；
- 没有数据集；
- 没有训练环境；
- 没有 checkpoint；
- 没有已完成训练结果；
- 目标不是论文 Demo，而是最终上线产品；
- `ai算法开发方案_V4(1).docx` 与 `模型训练报告(1).docx` 属于其他团队，只能参考架构和经验，禁止把其中数据、模型、指标或完成状态写成本项目成果；
- 本项目正式路线**不使用 CHARLS**，不得申请、下载、处理或训练 CHARLS 数据。

把两份参考文档放入：

```text
docs/reference/
├── ai算法开发方案_V4(1).docx
└── 模型训练报告(1).docx
```

在 Codex 中发送：

```text
/goal 这是一个面向正式上线的全新健康评估模型项目。当前没有代码、数据集、环境、checkpoint或训练结果。读取 HEALTH_MODEL_PRODUCTION_LOOP.md 和 docs/reference/ 下两份其他团队参考文档。CHARLS因商业使用限制被永久排除，不得申请、下载或训练。严格按 HEALTH_MODEL_PRODUCTION_LOOP.md 持续执行：先建立项目与隔离环境；用NHANES完成工程基线和数据管线验证，但不得将其标记为中国上线最终模型；同时完成商业可用中国目标人群数据的需求、许可审计、采集方案和验收门槛。没有商业授权数据时只能完成工程基线，禁止宣称产品模型已完成。数据到位后继续完成正式训练、独立验证、校准、解释、ONNX部署和自动验收。不要伪造数据、授权、指标或完成状态。
```

---

# 1. 总目标

开发家庭健康管理终端的健康风险评估模型，候选输出：

1. 高血压风险 HT；
2. 糖尿病风险 DM；
3. 心脏病风险 Heart；
4. 中风风险 Stroke；
5. 代谢、心血管、器官功能、生活方式评分；
6. 综合健康 Grade；
7. 输入完整度、缺失项、代理项；
8. 校准后风险概率；
9. 可解释结果；
10. 本机推理接口；
11. ONNX 和 RK3568 部署准备。

所有输出必须包含：

```text
本结果仅用于健康管理和风险筛查参考，不构成医疗诊断，不能替代医生。
```

产品是否属于医疗器械取决于最终预期用途、宣传文案和功能边界。模型开发期间不得自行承诺“诊断”“确诊”“治疗决策”能力。

---

# 2. 数据路线

## 2.1 永久排除 CHARLS

执行以下硬规则：

- 不下载 CHARLS；
- 不申请 CHARLS；
- 不使用其他团队的 CHARLS 数据；
- 不使用其他团队的 CHARLS checkpoint；
- 不把 CHARLS 指标复制为本项目结果；
- 不把 CHARLS 作为上线模型训练数据；
- 从项目计划、下载脚本和验收项中删除 CHARLS。

生成：

```text
reports/charls_exclusion_decision.md
```

记录排除原因：官方用户条款限制商业用途，本项目目标为正式上线。

## 2.2 NHANES 的定位

NHANES 仅用于：

- 验证数据工程；
- 建立标签构造流程；
- 训练 Logistic Regression、Random Forest、XGBoost/LightGBM、MLP 等基线；
- 验证评估、校准、解释、API 和 ONNX 管线；
- 识别特征、单位和缺失处理问题。

NHANES 不得被标记为：

- 中国目标人群最终训练数据；
- 中国上线模型临床验证数据；
- 最终产品性能证据；
- 中国人群普适性证明。

所有 NHANES 报告标题必须包含：

```text
工程基线 / 美国人群公共数据 / 非中国上线最终模型
```

## 2.3 正式上线数据

最终模型只能使用满足以下任一条件的数据：

### 路线 A：商业授权数据

数据供应方书面确认：

- 可用于商业机器学习训练；
- 可生成和部署衍生模型；
- 模型权重可随产品交付；
- 允许持续迭代；
- 明确原始数据保留和删除期限；
- 明确地域、主体和产品范围；
- 不限制上线销售；
- 不存在禁止模型训练的条款。

### 路线 B：医院或体检中心合作

必须具备：

- 合作协议；
- 数据处理协议；
- 数据授权范围；
- 伦理或合规审查；
- 去标识化方案；
- 数据安全责任；
- 模型训练和商业部署权利；
- 原始数据不可擅自复制或转移；
- 明确是否允许发布或交付模型权重。

### 路线 C：产品自采

必须具备：

- 清晰隐私政策；
- 单独同意；
- 训练用途告知；
- 最小必要采集；
- 撤回机制；
- 删除机制；
- 去标识化或匿名化；
- 数据访问控制；
- 审计日志；
- 数据保留期限；
- 未成年人专门规则；
- 跨境处理审查；
- 伦理和法务确认。

Codex不得自行判断合同有效性。需要法务确认的条款写入：

```text
BLOCKERS.md
reports/data_rights_due_diligence.md
```

---

# 3. 项目初始化

创建唯一目录：

```text
health-risk-model/
```

结构：

```text
health-risk-model/
├── AGENTS.md
├── GOAL.md
├── EVALS.md
├── LOOP_STATE.md
├── PROGRESS.md
├── BLOCKERS.md
├── README.md
├── pyproject.toml
├── configs/
├── data/
│   ├── raw/
│   ├── interim/
│   ├── processed/
│   ├── external/
│   └── rejected/
├── docs/
│   ├── reference/
│   ├── data/
│   ├── compliance/
│   └── model/
├── reports/
├── src/
│   └── health_model/
├── scripts/
├── tests/
├── checkpoints/
├── artifacts/
├── deploy/
└── expected/
```

创建项目内：

```text
.venv-health
```

禁止：

- 使用 Conda base 安装；
- 使用系统全局 pip；
- 修改系统 PATH；
- 删除其他项目环境；
- 修改项目目录之外文件；
- 终止无关进程。

生成：

```text
reports/environment_report.md
requirements/locked.txt
scripts/check_environment.py
```

初始化 Git，数据、凭据和大型 checkpoint 不提交仓库。

---

# 4. 参考文档审计

读取两份其他团队文档，生成：

```text
reports/reference_review.md
```

按以下分类记录：

1. 可借鉴的工程设计；
2. 需要重新验证的医学规则；
3. 不可复用的数据资产；
4. 不可复用的训练结果；
5. 不可复用的 checkpoint；
6. 与本项目上线目标冲突的内容；
7. 本项目最终决定。

禁止复制其他团队报告后修改标题。

---

# 5. 产品数据需求规范

生成：

```text
docs/data/product_dataset_spec.md
docs/data/feature_dictionary.csv
docs/data/label_specification.md
docs/compliance/data_rights_checklist.md
```

## 5.1 静态输入候选

- age
- gender
- height
- weight
- bmi
- waist
- sbp
- dbp
- glucose
- hba1c
- total_cholesterol
- hdl
- ldl
- triglycerides
- creatinine
- bun
- egfr
- uric_acid
- wbc
- hemoglobin
- platelet
- smoking
- alcohol
- medication
- disease_history

每个字段记录：

- 中英文名称；
- 单位；
- 类型；
- 合法范围；
- 是否必填；
- 缺失策略；
- 来源；
- 是否实测；
- 是否代理；
- 标签关系；
- 泄漏风险；
- 产品端采集方式。

## 5.2 正式数据最低验收

在正式训练前必须检查：

- 数据主体范围；
- 中国目标人群覆盖；
- 年龄段覆盖；
- 性别覆盖；
- 城乡和地区覆盖；
- 慢病阳性样本；
- 原始测量方式；
- 单位一致性；
- 诊断标签来源；
- 药物使用；
- 随访时间；
- 重复受试者；
- 数据授权证据。

数据规模不预先伪定。Codex根据真实标签阳性数、任务数、特征缺失率和模型复杂度生成样本量分析：

```text
reports/sample_size_analysis.md
```

样本不足时优先降低模型复杂度或减少任务，不得用合成复制补足正式医学性能。

---

# 6. Phase A：NHANES 工程基线

从 CDC/NCHS 官方来源下载 NHANES 公共使用文件。

优先选择字段相对完整且可合并的周期。不得使用 Kaggle、网盘、个人 GitHub 副本。

下载候选：

- Demographics；
- Body Measures；
- Blood Pressure；
- Glycohemoglobin；
- Glucose；
- Biochemistry；
- Cholesterol、HDL、LDL、Triglycerides；
- CBC；
- Diabetes Questionnaire；
- Medical Conditions；
- Smoking；
- Alcohol；
- Prescription Medications；
- Physical Activity；
- Sleep。

保存：

```text
data/raw/nhanes/<cycle>/
```

要求：

- 官方数据文件；
- 官方文档和 codebook；
- 访问日期；
- URL 清单；
- SHA256；
- 文件大小；
- 版权和使用说明；
- 原始文件只读；
- SEQN 人物级合并；
- 禁止按行号拼接；
- 检查周期间变量变化。

生成：

```text
reports/nhanes_download_report.md
reports/nhanes_schema_audit.md
docs/data/nhanes_variable_mapping.csv
```

---

# 7. Phase A 数据工程

建立统一数据适配层，训练脚本不得直接散落读取 XPT。

检查：

- 重复 SEQN；
- 缺失；
- 单位；
- 合法范围；
- 标签冲突；
- 年龄适用范围；
- 血压多次测量；
- 糖尿病前期；
- 自报与实测；
- 特征标签泄漏。

划分：

```text
Train 70%
Validation 20%
Test 10%
```

人物级互斥，固定 seed=42。Test不得用于阈值、校准或调参。

生成：

```text
reports/eda_report.html
reports/data_quality_report.md
reports/label_audit.md
reports/split_report.md
```

---

# 8. Phase A 模型范围

第一版只做静态模型。

不得使用虚假的 7 天穿戴时序。
不得复制其他团队模拟穿戴数据。

任务：

- HT；
- DM；
- Heart；
- Stroke；
- 四维评分；
- 规则版 Grade；
- 输入质量。

标签要求：

- HT 结合实测、诊断史和药物；
- DM 结合 HbA1c、血糖、诊断史和药物；
- 糖尿病前期不等于糖尿病；
- Heart 和 Stroke 自报标签标记较低置信度；
- Grade 无真实专家标签时使用透明规则引擎，不得宣传为训练得到的临床分类模型。

基线：

1. 医学规则；
2. Logistic Regression；
3. Random Forest；
4. XGBoost 或 LightGBM；
5. 简单 MLP；
6. 基线充分后才评估 FT-Transformer。

指标：

- ROC-AUC；
- PR-AUC；
- F1；
- Balanced Accuracy；
- Sensitivity；
- Specificity；
- Brier；
- ECE；
- 95% Bootstrap CI；
- 年龄、性别、缺失率亚组。

产物：

```text
checkpoints/engineering_baselines/
reports/engineering_baseline_report.md
predictions/engineering_test_predictions.csv
```

每份报告必须明确：

```text
该结果仅用于工程验证，不代表中国目标人群上线性能。
```

---

# 9. Phase B：正式产品数据接入门槛

只有满足以下条件，才进入正式训练：

1. 数据文件真实到位；
2. 授权证据归档；
3. 法务确认可商业训练和部署；
4. 数据去标识化；
5. 数据字典完整；
6. 标签来源明确；
7. 单位和范围审计通过；
8. 人物ID可用于防泄漏；
9. Train/Validation/Test 可人物级隔离；
10. 目标人群覆盖合理；
11. 医疗/伦理审查完成；
12. 不存在禁止发布衍生模型的条款。

将证据放入：

```text
docs/compliance/data_rights_evidence/
```

Codex只能记录，不得修改合同或伪造批准。

未满足时：

```text
产品正式训练 = BLOCKED
工程基线 = 可以继续
```

---

# 10. Phase B：正式模型选择

先在正式数据上重新训练基线，再决定是否使用复杂模型。

增量实验：

- P0：规则模型；
- P1：LightGBM/XGBoost；
- P2：MLP；
- P3：FT-Transformer；
- P4：Masked Feature Pretraining；
- P5：年龄/Life Stage Token；
- P6：FiLM；
- P7：只有真实穿戴数据到位后加入 TCN；
- P8：Adapter 和 Prototype 只有消融证明有效才保留。

不得默认复制其他团队全部架构。

正式模型必须显著优于简单基线，且：

- 校准更好；
- 亚组不明显退化；
- 缺失场景可控；
- 可解释；
- 端侧可部署；
- 参数复杂度有证据支持。

---

# 11. 正式训练、评估与校准

要求：

- checkpoint 可恢复；
- 每 epoch 保存模型、优化器、调度器、config、seed；
- NaN/Inf 检测；
- Test 完全隔离；
- Validation 选择阈值和校准参数；
- 95% CI；
- 多中心或时间外验证优先；
- 性别、年龄、地区、设备和缺失亚组；
- 分布偏移；
- OOD与拒识；
- 医学专家复核错误案例。

若没有真实 Grade 专家标签：

- 保留规则 Grade；
- 不训练四分类头；
- 不声明 Grade 准确率。

---

# 12. 隐私与安全工程

建立：

```text
docs/compliance/privacy_design.md
docs/compliance/data_flow.md
docs/compliance/retention_policy.md
docs/compliance/access_control.md
docs/compliance/incident_response.md
```

要求：

- 医疗健康数据按敏感个人信息处理；
- 单独同意；
- 最小必要；
- 用途限定；
- 访问控制；
- 审计日志；
- 加密；
- 去标识化；
- 可撤回；
- 可删除；
- 保留期限；
- 未成年人专门规则；
- 跨境处理检查；
- 训练数据与在线用户数据分离；
- 默认本地推理时不上传原始健康数据。

日志不得保存可识别个人健康明细。

---

# 13. 模型导出和本机接口

完成：

```text
PyTorch → ONNX → ONNX Runtime
```

ONNX要求：

- checker通过；
- 至少1000个真实 Test 样本与PyTorch对齐；
- 输出误差报告；
- 输入 schema；
- 输出 schema；
- 单位校验；
- 缺失标记；
- 模型版本；
- 校准参数。

接口：

- CLI；
- `/health`
- `/model/info`
- `/predict`
- `/explain`
- `/batch-predict`

默认监听：

```text
127.0.0.1
```

没有 RK3568 实机时：

- 不生成假 `.rknn`；
- 不声称板端实测；
- 准备转换脚本、校准集和板端测试脚本；
- 写入 BLOCKERS.md。

---

# 14. Loop 和关机恢复

维护：

- `AGENTS.md`
- `GOAL.md`
- `EVALS.md`
- `LOOP_STATE.md`
- `PROGRESS.md`
- `BLOCKERS.md`
- `expected/required_files.json`
- `scripts/verify_delivery.py`

每个长任务记录：

- 阶段；
- 命令；
- PID；
- 输入；
- 输出；
- checkpoint；
- 恢复命令；
- 进度；
- 错误；
- 下一步。

要求：

- 数据处理幂等；
- checkpoint可恢复；
- 不频繁轮询；
- 只读日志尾部；
- 不反复读取大型文档；
- 中断后从磁盘状态恢复；
- 不删除最后一个有效 checkpoint。

---

# 15. 当前首次 Loop 的完成条件

当前没有正式产品数据，因此首次 Loop 可以完成：

1. 项目和隔离环境；
2. 参考文档审计；
3. CHARLS 排除决策；
4. 产品数据需求；
5. 数据权利清单；
6. NHANES官方下载和工程基线；
7. 数据管线；
8. 标签审计；
9. 基线训练；
10. 工程评估、解释、API和ONNX；
11. 正式产品数据合作/自采方案；
12. 明确 BLOCKERS。

不得将首次 Loop 标记为“产品模型完成”。

准确状态应为：

```text
工程基线完成；
正式上线模型等待商业授权中国目标人群数据。
```

---

# 16. 最终上线验收

只有正式产品数据到位后，`scripts/verify_delivery.py` 才允许验证：

1. 商业训练和部署权利证据；
2. 数据 hash；
3. 人物级无泄漏；
4. 标签定义；
5. 简单基线；
6. 正式模型；
7. 独立 Test；
8. 外部或时间外验证；
9. 校准；
10. 鲁棒性；
11. 公平性；
12. 可解释性；
13. OOD/拒识；
14. ONNX一致性；
15. API；
16. 隐私和安全材料；
17. 医疗免责声明；
18. 无假数据、假授权、假指标。

缺少正式产品数据或授权时，验收必须失败并给出真实阻塞，不得降低标准。
