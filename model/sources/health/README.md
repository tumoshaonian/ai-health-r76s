# 家庭健康风险评估模型

> 当前状态：NHANES 工程基线已通过自动验收；正式上线模型等待商业授权的中国目标人群数据。

本仓库面向数据工程、模型训练、评估、校准、解释与端侧部署准备。Phase A 使用 CDC/NCHS 官方 NHANES 2015–2016、2017–2018 公共使用文件验证工程链路。

NHANES 是美国人群公共数据，绝不作为中国目标人群最终训练数据、临床验证证据或产品性能证明。CHARLS 已永久排除。

## 合成软件 Demo

在真实商业授权数据到位前，可运行一套严格隔离的 AI 合成数据 Demo。v2 使用公开中国人群汇总统计约束部分边际分布，但没有真实中国个体数据；它仅演示数据管线、训练、校准和推理交互，不是产品模型，不得用于医学决策或性能宣传。

```powershell
.\.venv-health\Scripts\python.exe scripts\run_synthetic_demo_loop.py
```

该命令执行一整轮安全 Demo Loop，并要求产品就绪和最终产品验收保持 `BLOCKED`。也可以分步运行：

```powershell
.\.venv-health\Scripts\python.exe scripts\generate_synthetic_demo.py
.\.venv-health\Scripts\python.exe scripts\train_synthetic_demo.py
'{"age":50,"gender":1,"bmi":24}' | .\.venv-health\Scripts\python.exe scripts\demo_predict_cli.py
.\.venv-health\Scripts\python.exe scripts\verify_synthetic_demo.py
```

重复执行完整安全 Loop（包含测试、工程验收和产品 fail-closed 复核）：

```powershell
.\.venv-health\Scripts\python.exe scripts\run_synthetic_demo_loop.py
```

完整边界和产物说明见 `docs/synthetic_demo.md`。合成资产只允许写入 `data/synthetic_demo/`、`checkpoints/synthetic_demo/` 和 `deploy/demo/`，不会通过正式产品数据门禁。

## 透明工程规则输出

工程 API、CLI 和合成 Demo CLI 会返回输入质量，以及代谢、心血管、器官功能、生活方式四维对象。规则 Grade 与 NHANES 模型告警分开，并固定标记为非临床、非训练模型。缺少实验室方法、参考区间或临床上下文时，器官功能分返回 `null`，不会把缺失数据包装成“正常”。

规则明细、来源和限制见 `docs/model/engineering_rule_scores.md`。这些输出只用于接口和解释链路演示，不是中国人群正式健康评分。

## 环境

```powershell
.\.venv-health\Scripts\python.exe scripts\check_environment.py
.\.venv-health\Scripts\python.exe -m pytest
.\.venv-health\Scripts\python.exe scripts\verify_delivery.py --engineering-only
.\.venv-health\Scripts\python.exe scripts\check_product_phase_readiness.py
```

所有输出必须附带：

> 本结果仅用于健康管理和风险筛查参考，不构成医疗诊断，不能替代医生。

正式训练入口受数据权利和质量双门禁控制，缺少真实证据时自动失败。详见 `BLOCKERS.md` 与 `docs/compliance/data_rights_checklist.md`。

Phase B 正式简单基线入口已经准备好，但当前执行必须返回退出码 `2`，且不得创建产品候选 checkpoint：

```powershell
.\.venv-health\Scripts\python.exe scripts\train_product_simple_baseline.py
```

正式选模和产品 ONNX 均通过后，可运行隔离的候选 API 烟雾或本机服务；当前缺少授权数据时两者必须在生成 API 证据或监听端口前返回退出码 `2`：

```powershell
.\.venv-health\Scripts\python.exe scripts\verify_product_candidate_api.py
.\.venv-health\Scripts\python.exe scripts\serve_product_candidate_api.py
```

候选 API 不加载 NHANES 或合成 Demo，默认仅监听 `127.0.0.1:8010`，所有输出保持 `candidate_only=true`、`product_model_complete=false`。详见 `docs/model/product_candidate_api_gate.md`。
