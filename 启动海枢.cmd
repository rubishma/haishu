@echo off
setlocal
cd /d "%~dp0"
python -X utf8 -B local_web.py start --open
if errorlevel 1 pause
