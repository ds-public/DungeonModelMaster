@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe python -m venv .venv || exit /b 1
set "LIST=requirements-gui.txt"
if /i "%~1"=="cli" set "LIST=requirements.txt"
if /i "%~1"=="dev" set "LIST=ai_temporary\requirements-dev.txt"
.venv\Scripts\python.exe -m pip install --disable-pip-version-check --no-cache-dir --only-binary :all: -r %LIST% || exit /b 1
echo Setup completed.
