@echo off
cd /d "%~dp0"

echo Starting server...
echo Open: http://localhost:8765
echo Press Ctrl+C to stop
echo.
server.exe
pause
