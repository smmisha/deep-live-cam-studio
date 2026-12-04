@echo off
title Deep-Live-Cam Studio (Web)
cd /d "%~dp0"
if not exist "%~dp0Deep-Live-Cam\venv\Scripts\activate.bat" (
    echo [ERROR] Virtual environment not found at "%~dp0Deep-Live-Cam\venv".
    echo Please run setup.ps1 first.
    pause
    exit /b 1
)
call "%~dp0Deep-Live-Cam\venv\Scripts\activate.bat"
echo Starting Deep-Live-Cam Studio at http://127.0.0.1:8000
start "" http://127.0.0.1:8000
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Server exited with error code %ERRORLEVEL%.
    pause
)
