@echo off
setlocal
cd /d "%~dp0"
py -3.12 live_demo.py
if errorlevel 1 pause
