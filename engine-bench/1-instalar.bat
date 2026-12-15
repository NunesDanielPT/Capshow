@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "UV_INSTALL_DIR=%~dp0ferramentas"
set "UV_NO_MODIFY_PATH=1"
set "UV_PYTHON_INSTALL_DIR=%~dp0ferramentas\python"
set "UV_CACHE_DIR=%~dp0ferramentas\cache"
set "HF_HOME=%~dp0modelos"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
set "PYTHONUTF8=1"
rem Started from PowerShell 7, its module path would break Windows PowerShell below.
set "PSModulePath="
if not defined CAPSHOW_CPU where nvidia-smi >nul 2>nul || (echo Nao encontrei o driver da NVIDIA. Instala-o e tenta outra vez. & pause & exit /b 1)
if not exist "ferramentas\uv.exe" powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
if not exist "ferramentas\uv.exe" (echo Falhou a instalacao do uv. Verifica a internet. & pause & exit /b 1)
"ferramentas\uv.exe" venv --python 3.12 --clear .venv || goto erro
"ferramentas\uv.exe" pip install --python .venv torch --torch-backend=auto || goto erro
"ferramentas\uv.exe" pip install --python .venv -r app\requirements.txt || goto erro
".venv\Scripts\python.exe" -c "import torch,sys; ok=torch.cuda.is_available(); print('GPU:', torch.cuda.get_device_name() if ok else 'NAO DETETADA'); sys.exit(not ok and not __import__('os').environ.get('CAPSHOW_CPU'))" || goto erro
echo ok> ".venv\pronto.txt"
echo.
echo Pronto. Poe os audios nas pastas audio\pt e audio\en e faz o teste, 2-testar.bat
pause
exit /b 0
:erro
echo.
echo Alguma coisa falhou. Copia o texto desta janela e envia-mo.
pause
exit /b 1
