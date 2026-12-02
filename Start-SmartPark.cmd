@echo off
setlocal
cd /d "%~dp0"
if not exist "libraries\.venv\Scripts\python.exe" (
    echo The SmartPark Python environment is missing. See README.md for setup.
    pause
    exit /b 1
)
echo Open http://127.0.0.1:8000/ in your browser after startup completes.
echo Keep this window open while using SmartPark. Press Ctrl+C to stop it.
echo.
"libraries\.venv\Scripts\python.exe" -m server.start_smartpark
if errorlevel 1 pause
