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
if not exist ".venv\Scripts\python.exe" (echo Corre primeiro o 1-instalar.bat & pause & exit /b 1)
".venv\Scripts\python.exe" app\bench.py --recalcular %* || (echo. & echo O teste parou. Copia o texto desta janela e envia-mo. & pause & exit /b 1)
start "" "resultados\relatorio.html"
pause
