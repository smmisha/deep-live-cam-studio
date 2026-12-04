@echo off
title Deep-Live-Cam Studio
cd /d "%~dp0"
if not exist "%~dp0Deep-Live-Cam\venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found at "%~dp0Deep-Live-Cam\venv".
    echo Please run setup.ps1 or DeepLiveCam_Setup.exe first.
    pause
    exit /b 1
)
if exist "%~dp0Deep-Live-Cam\venv\Scripts\pythonw.exe" (
    if "%~1"=="" (
        start "" "%~dp0Deep-Live-Cam\venv\Scripts\pythonw.exe" "%~dp0app_launcher.py"
        exit /b 0
    )
)
"%~dp0Deep-Live-Cam\venv\Scripts\python.exe" "%~dp0app_launcher.py" %*
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Deep-Live-Cam Studio exited with error code %ERRORLEVEL%.
    pause
    exit /b %ERRORLEVEL%
)
