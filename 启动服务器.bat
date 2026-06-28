@echo off
cd /d "%~dp0"

set PYTHON=python\python.exe
if not exist "%PYTHON%" (
    set PYTHON=python
)

"%PYTHON%" --version >nul 2>&1
if %errorlevel% neq 0 (
    echo Python NOT found!
    echo Download: https://www.python.org/downloads/
    echo.
    pause
    goto :end
)

echo Starting server...
echo Open: http://localhost:8765
echo Press Ctrl+C to stop
echo.
"%PYTHON%" server.py
pause
:end
