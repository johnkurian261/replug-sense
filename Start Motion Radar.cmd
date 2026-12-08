@echo off
setlocal
set "radar_python=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if exist "%radar_python%" (
    "%radar_python%" "%~dp0radar\app.py" %*
) else (
    py -3.12 "%~dp0radar\app.py" %*
)
if errorlevel 1 pause
