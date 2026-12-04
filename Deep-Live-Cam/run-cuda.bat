@echo off
if exist "%~dp0venv\Scripts\activate.bat" (
    call "%~dp0venv\Scripts\activate.bat"
)
python run.py --execution-provider cuda %*
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Deep-Live-Cam exited with error code %ERRORLEVEL%.
    pause
)
