@echo off
setlocal
set "PYTHONPATH=%~dp0src;%~dp0packages\dungeon_kit"
start "" "%~dp0.venv\Scripts\pythonw.exe" -m dungeon_model_master.gui %*
