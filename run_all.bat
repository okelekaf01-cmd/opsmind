@echo off
title OpsMind Launcher
cd /d "%~dp0"

echo ================================
echo  OpsMind - Start All Services
echo  Backend : http://localhost:8000
echo  Frontend: http://localhost:3000
echo ================================
echo.

echo Starting backend API...
start "OpsMind Backend" cmd /k "cd /d %~dp0 && D:\anaconda\envs\opmind\python.exe -m uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000"

echo Waiting for backend...
timeout /t 3 /nobreak >nul

echo Starting frontend...
start "OpsMind Frontend" cmd /k "cd /d %~dp0\frontend && npm run dev"

echo.
echo Done! Open http://localhost:3000 in your browser.
echo.
pause
