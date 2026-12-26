@echo off
setlocal
set "PYTHONPATH=%~dp0.;%~dp0packages\dungeon_kit"
if not defined DMM_ROOT set "DMM_ROOT=%~dp0Samples\DungeonModel"
"%~dp0.venv\Scripts\python.exe" -m dungeon_model_master %*
exit /b %ERRORLEVEL%
