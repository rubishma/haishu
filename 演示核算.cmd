@echo off
setlocal
pushd "%~dp0"
if /i "%~1"=="--no-open" (
    python -X utf8 -B demo.py
) else (
    python -X utf8 -B demo.py --open
)
set "ret=%errorlevel%"
if not "%ret%"=="0" if /i not "%~1"=="--no-open" pause
popd
exit /b %ret%
