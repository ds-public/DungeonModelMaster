@echo off
setlocal
set "PYTHONPATH=%~dp0src;%~dp0packages\dungeon_kit"
if not defined DMM_ROOT set "DMM_ROOT=%~dp0."
start "" "%~dp0.venv\Scripts\pythonw.exe" -m dungeon_model_master.gui %*
