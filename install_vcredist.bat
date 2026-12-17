@echo off
rem Install Microsoft VC++ runtime (needed by the bundled Python on Windows 7)
rem Double-click this file and confirm the UAC prompt.
cd /d %~dp0
if not exist "runtime\vc_redist.x64.exe" (
    echo vc_redist.x64.exe not found in runtime folder.
    pause
    exit /b 1
)
echo Installing VC++ runtime, please confirm the UAC prompt...
runtime\vc_redist.x64.exe /install /quiet /norestart
if errorlevel 1 (
    echo.
    echo Install failed with code %errorlevel%.
    echo Try running this file as administrator.
) else (
    echo.
    echo Install finished.
    echo Now run selftest.bat to verify.
)
pause
