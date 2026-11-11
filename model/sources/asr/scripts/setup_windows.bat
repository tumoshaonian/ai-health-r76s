@echo off
setlocal
cd /d "%~dp0\.."

set "PYTHONUTF8=1"
set "PIP_NO_CACHE_DIR=1"
where py >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python launcher py.exe was not found. Install Python 3.12 x64 first.
  pause
  exit /b 1
)

if not exist ".venv-sherpa\Scripts\python.exe" (
  py -3.12 -m venv .venv-sherpa || goto :failed
)

echo [1/4] Installing lightweight CPU runtime inside .venv-sherpa...
".venv-sherpa\Scripts\python.exe" -m pip install -r requirements\requirements-runtime.txt || goto :failed
echo [2/4] Checking dependency consistency...
".venv-sherpa\Scripts\python.exe" -m pip check || goto :failed
echo [3/4] Checking the official Sherpa model...
if not exist "models\sherpa\sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05\encoder.int8.onnx" (
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\download_sherpa_model.ps1 || goto :failed
)
echo [4/4] Running a real-audio model smoke test...
".venv-sherpa\Scripts\python.exe" scripts\verify_sherpa.py || goto :failed

echo [OK] Sherpa CPU runtime is ready. No Conda or system Python files were modified.
pause
exit /b 0

:failed
echo [ERROR] Setup failed. Review the message above; partial venv files are preserved for retry.
pause
exit /b 1
