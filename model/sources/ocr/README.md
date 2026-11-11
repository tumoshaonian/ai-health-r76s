# 家庭健康管理体检报告 OCR 产品模块

本仓库用于建立本地体检报告 OCR、结构化提取和人工确认模块。目标是减少人工录入工作量，并把用户确认后的结构化指标交给家庭健康管理系统。

当前状态：本地 OCR 工程 Demo 已完成并通过自动化工程回归；官方 PP-OCRv5
工程基线、结构化提取、人工确认、API/Web、CLI、隐私日志和恢复 loop 均可运行。
当前没有真实脱敏产品数据、商业使用权、独立验证、正式产品模型、RKNN 或 RK3568
实机结果，因此工程结果只标记为 `PASS_ENGINEERING_ONLY`，`product_complete=false`。

## 不可越过的边界

- OCR 结果在人工确认前不能写入正式健康数据。
- 未确认数值不能触发高风险健康结论。
- 本模块不提供疾病诊断，不能替代医生或医疗机构报告。
- 合成报告只用于工程测试，不证明真实体检报告性能。
- 不支持的格式、语言、模板或图片质量必须返回“不支持”或“需要人工处理”。
- 真实报告只允许本地处理，不发送给外部 MCP、云 OCR 或远程大模型。

## 当前入口

持续验收入口固定为项目内 `.venv-ocr` 下的 Python：

```powershell
.\.venv-ocr\Scripts\python.exe scripts\run_loop.py
```

正式证据注册表门禁（当前无授权数据时预期返回退出码 2 和 `BLOCKED`）：

```powershell
.\.venv-ocr\Scripts\python.exe scripts\validate_evidence_registry.py --stage pre_onnx
```

该门禁要求正式证据位于项目内、逐文件 SHA-256 绑定、明确产品范围并包含审批元数据；
`data/synthetic/`、隔离区、工程候选、运行时文件和日志不能充当正式产品证据。

工程 Demo CLI：

```powershell
.\.venv-ocr\Scripts\health-ocr.exe analyze data\synthetic\synthetic_clean.png --output runtime\demo-result.json --synthetic-engineering-only
```

本地 Web/API（需要在当前终端设置自行生成的 24 字符以上随机令牌）：

```powershell
$env:HEALTH_OCR_LOCAL_TOKEN="<local-random-token>"
$env:HEALTH_OCR_DATA_KEY="<base64url-encoded-random-32-byte-key>"
.\.venv-ocr\Scripts\health-ocr.exe serve
```

Offline task-key rotation requires stopping the OCR service first. Supply both secrets through the
current process environment, never as command-line arguments:

```powershell
$env:HEALTH_OCR_DATA_KEY="<current-base64url-32-byte-key>"
$env:HEALTH_OCR_NEW_DATA_KEY="<new-base64url-32-byte-key>"
.\.venv-ocr\Scripts\python.exe scripts\rotate_task_data_key.py
```

After a successful result, replace the externally managed active key with the new value before
restarting the service. This engineering procedure is not evidence of RK3568 secure-key storage.

默认只监听 `127.0.0.1:8765`。真实报告不得使用
`--synthetic-engineering-only`，也不得发送给外部服务。

状态见 `state/loop_state.json`，项目索引见 `docs/PROJECT_INDEX.md`，外部阻塞见 `docs/KNOWN_BLOCKERS.md`。
