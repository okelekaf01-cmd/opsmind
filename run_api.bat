@echo off
title OpsMind Backend (port 8000)
cd /d "%~dp0"

echo ================================
echo  OpsMind Backend API
echo  http://localhost:8000
echo  Docs: http://localhost:8000/docs
echo ================================
echo.

D:\anaconda\envs\opmind\python.exe -m uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000

pause
