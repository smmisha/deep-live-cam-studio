@echo off
title Deep-Live-Cam
cd /d "%~dp0Deep-Live-Cam"
if not exist "%~dp0Deep-Live-Cam\venv\Scripts\activate.bat" (
    echo [ERROR] Virtual environment not found at "%~dp0Deep-Live-Cam\venv".
    echo Please run setup.ps1 first.
    pause
    exit /b 1
)
call "%~dp0Deep-Live-Cam\venv\Scripts\activate.bat"
python run.py %*
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Deep-Live-Cam exited with error code %ERRORLEVEL%.
    pause
)
