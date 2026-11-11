# 本机流式 ASR API V2

## 启动与边界

```powershell
.\.venv-sherpa\Scripts\python.exe -m local_api.server --host 127.0.0.1 --port 6006
```

服务拒绝任何非 `127.0.0.1` 的绑定参数。音频只在内存中处理，不写磁盘，不发送到远程服务。

## 健康检查

`GET /health`

```json
{
  "status": "ok",
  "service": "family-health-local-asr",
  "sample_rate": 16000,
  "model_loaded": false,
  "network_scope": "loopback-only"
}
```

模型延迟加载，因此 `model_loaded: false` 不代表异常。

## WebSocket

端点：`ws://127.0.0.1:6006/ws/asr`

连接后服务先发送：

```json
{"type":"ready","sample_rate":16000,"encoding":"pcm_s16le"}
```

开始会话：

```json
{"type":"start","sample_rate":16000}
```

收到 `started` 后发送 16 kHz、单声道、signed 16-bit little-endian PCM 二进制帧。建议每帧 1600 个采样（100 ms）；服务会在内存中拼接不足一块的数据。

识别中：

```json
{"type":"partial","text_raw":"妈妈今天","text_normalized":"妈妈今天"}
```

结束当前句：

```json
{"type":"stop"}
```

最终响应：

```json
{"type":"final","text_raw":"妈妈今天血压一百二十比八十","text_normalized":"妈妈今天血压一百二十比八十"}
```

取消发送 `{"type":"cancel"}`；保活发送 `{"type":"ping"}`。错误统一为 `{"type":"error","message":"..."}`。断开连接后服务清理会话缓存。

## 退出

在 API 控制台按 `Ctrl+C`。自动验收会启动本机服务、请求健康检查、停止自己的进程并确认 6006 端口可重新绑定。
