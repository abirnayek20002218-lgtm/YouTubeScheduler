@echo off
title YouTubeScheduler
color 0C

echo.
echo  ============================================
echo   YouTubeScheduler - YouTube Upload Automation
echo  ============================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found! Please install Python 3.10+ from https://python.org
    pause
    exit /b 1
)

echo [1/3] Checking dependencies...
pip show fastapi >nul 2>&1
if errorlevel 1 (
    echo [2/3] Installing dependencies...
    pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install dependencies. Check your internet connection.
        pause
        exit /b 1
    )
) else (
    echo [2/3] Dependencies OK.
)

echo [3/3] Starting server...
echo.
echo  Dashboard will open at: http://127.0.0.1:8000
echo  Press Ctrl+C to stop the server.
echo.

start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8000"
python main.py

pause
