@echo off
title YouTubeScheduler EXE Builder
color 0C

echo ==============================================
echo   Building YouTubeScheduler Standalone EXE App
echo ==============================================
echo.

pip show pyinstaller >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing PyInstaller...
    pip install pyinstaller
)

echo [INFO] Building the executable file...
echo.

python -m PyInstaller --noconfirm YouTubeScheduler.spec

if errorlevel 0 (
    echo.
    echo ==============================================
    echo   SUCCESS! Standalone EXE has been built!
    echo   You can find the EXE file inside "dist":
    echo   d:\softwer\YouTubeScheduler\dist\YouTubeScheduler.exe
    echo ==============================================
) else (
    echo [ERROR] PyInstaller compilation failed! Check the log messages above.
)

pause
