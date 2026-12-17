@echo off
rem Single-shot recognition diagnostic.
rem Prints the top-3 match and similarity score for each candidate region,
rem ignoring the confidence threshold, so you can see WHY a product was rejected.
rem Put a product on the scale, then double-click this file.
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

"%PY%" tools\probe.py %*
pause
