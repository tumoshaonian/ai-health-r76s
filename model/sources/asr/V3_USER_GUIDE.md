# 家庭健康语音盒 V3 使用与验收

## 功能边界

V3 复用现有 V2 Sherpa-ONNX ASR，不重新训练或替换语音转文字模型。新增功能包括：物理按键/键盘
触发、只录入血压和血糖、MeloTTS 回读确认、确认后写入 `data/healthbox.db`、红色录音 LED
抽象、用药提醒，以及 TV APP 使用的 FastAPI。

## Windows 开发机启动

```powershell
cd C:\Users\45277\Desktop\模型\语音转文字\家庭健康语音转文字_Codex_Goal_Loop\health_asr_codex_loop
$env:HEALTHBOX_API_TOKEN='请替换成长随机令牌'
.\.venv-sherpa\Scripts\python.exe -m uvicorn backend.server:app --host 127.0.0.1 --port 8000
```

服务启动后，在该终端按 Enter 模拟物理按键，然后口述：

```text
妈妈血压一百二十比八十
```

听到“妈妈血压一百二十比八十，对吗？”后回答“对”。只有确认后才会写入数据库。

查询状态：

```powershell
$headers=@{Authorization='Bearer 请替换成长随机令牌'}
Invoke-RestMethod http://127.0.0.1:8000/api/voice/status -Headers $headers
```

## 提醒 API

```powershell
$headers=@{Authorization='Bearer 请替换成长随机令牌'}
$body=@{
  time='08:00'
  member='妈妈'
  message='该吃降压药了'
  repeat='daily'
} | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/api/reminders -Method Post -Headers $headers -ContentType 'application/json' -Body $body
```

`repeat` 只允许 `once`、`daily`、`weekdays`。`once` 的播放历史保存在
`config/reminder_history.json`，重启后不会重复播报。

## 自动验收

```powershell
.\.venv-sherpa\Scripts\python.exe scripts\smoke_tts.py --play
.\.venv-sherpa\Scripts\python.exe scripts\smoke_v3_pipeline.py
.\.venv-sherpa\Scripts\python.exe scripts\smoke_v3_service.py
.\.venv-sherpa\Scripts\python.exe scripts\verify_v3.py
```

`verify_v3.py` 只有在自动软件门、RK3566 真机、10 次真人录入、5 次实体提醒播放和商业许可
审计全部有真实报告时才返回 0。

真人十次验收必须由本人在电脑前执行，工具会先询问同意，且不会保存录音：

```powershell
.\.venv-sherpa\Scripts\python.exe scripts\manual_v3_acceptance.py --operator "验收人姓名" --device-id "设备编号"
```

## RK3566 现场验收输入

正式部署前必须确定 GPIO 芯片/引脚、按键有效电平、红色 LED 引脚、声卡设备和系统服务用户。
没有这些硬件参数时只能使用键盘和 MockLED，不能宣称物理盒子验收完成。
