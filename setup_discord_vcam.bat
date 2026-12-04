@echo off
title Deep-Live-Cam - Install OBS Virtual Camera
cd /d "%~dp0"
echo ============================================================
echo Installing OBS Studio (includes OBS Virtual Camera driver)
echo Windows UAC prompt will ask for permission - click YES.
echo ============================================================
echo.
winget install --id OBSProject.OBSStudio -e --accept-package-agreements --accept-source-agreements
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [ERROR] OBS Studio installation failed or was cancelled.
    pause
    exit /b %ERRORLEVEL%
)
echo.
echo Checking virtual camera availability...
"%~dp0Deep-Live-Cam\venv\Scripts\python.exe" -c "import sys; sys.path.insert(0, r'%~dp0Deep-Live-Cam'); from modules import engine; print(engine.detect_virtual_camera())"
echo.
echo Done! In Discord: Settings -^> Voice ^& Video -^> Camera -^> OBS Virtual Camera
pause
