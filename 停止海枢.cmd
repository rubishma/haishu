@echo off
setlocal
cd /d "%~dp0"
python -X utf8 -B local_web.py stop
if errorlevel 1 pause
