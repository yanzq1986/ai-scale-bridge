@echo off
rem Self test: verify model loading, feature extraction and recognition
rem without camera and scale. Safe to run on a new machine.
rem Python: bundled runtime\python\python.exe first, otherwise python on PATH
cd /d %~dp0

set "PY=%~dp0runtime\python\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" -c "print(1)" >nul 2>&1
if errorlevel 1 (
    echo.
    echo [ERROR] Python cannot start on this machine.
    echo Source mode: run  pip install -r requirements.txt  first.
    echo Green package on Windows 7: run install_vcredist.bat first.
    echo.
    pause
    exit /b 1
)

"%PY%" tools\selftest.py
pause
