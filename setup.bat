@echo off
rem Prepares everything inside this folder. Run by the CAPSHOW window, which reads the @@ lines.
chcp 65001 >nul
cd /d "%~dp0"
set "UV_INSTALL_DIR=%~dp0ferramentas"
set "UV_NO_MODIFY_PATH=1"
set "UV_PYTHON_INSTALL_DIR=%~dp0ferramentas\python"
set "UV_CACHE_DIR=%~dp0ferramentas\uv"
set "UV_PYTHON_PREFERENCE=only-managed"
set "HF_HOME=%~dp0modelos"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
set "HF_HUB_DISABLE_PROGRESS_BARS=1"
set "PYTHONUTF8=1"
set "PSModulePath="
echo @@1
if not exist "ferramentas\uv.exe" powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
if not exist "ferramentas\uv.exe" exit /b 1
if not exist ".venv\Scripts\python.exe" "ferramentas\uv.exe" venv --python 3.12 .venv || exit /b 1
echo @@2
".venv\Scripts\python.exe" app\pick_torch.py || exit /b 1
echo @@3
".venv\Scripts\python.exe" -c "import importlib.metadata as m; print('torch==' + m.version('torch'))" > .venv\torch.txt || exit /b 1
"ferramentas\uv.exe" pip install --python .venv -r app\requirements.txt --constraint .venv\torch.txt || exit /b 1
echo @@4
".venv\Scripts\python.exe" app\models.py || exit /b 1
echo @@5
".venv\Scripts\python.exe" app\check_gpu.py
if errorlevel 3 (
  rem The card did not work with the engine: use the processor instead.
  ".venv\Scripts\python.exe" app\pick_torch.py --cpu || exit /b 1
  ".venv\Scripts\python.exe" app\check_gpu.py || exit /b 1
) else if errorlevel 1 exit /b 1
copy /y app\setup-id.txt ".venv\pronto.txt" >nul || exit /b 1
rem The download cache is no longer needed.
rmdir /s /q "ferramentas\uv" 2>nul
exit /b 0
