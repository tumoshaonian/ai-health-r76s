@echo off
setlocal
cd /d "%~dp0\.."
set "PYTHONUTF8=1"

if not exist ".venv-sherpa\Scripts\python.exe" (
  echo [ERROR] Sherpa runtime environment is missing. Run scripts\setup_windows.bat first.
  pause
  exit /b 1
)
if not exist "models\sherpa\sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05\encoder.int8.onnx" (
  echo [ERROR] Sherpa model is missing. Run scripts\setup_windows.bat first.
  pause
  exit /b 1
)

".venv-sherpa\Scripts\python.exe" -m local_api.server --host 127.0.0.1 --port 6006
set "APP_EXIT=%errorlevel%"
if not "%APP_EXIT%"=="0" pause
exit /b %APP_EXIT%
