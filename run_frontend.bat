@echo off
title OpsMind Frontend (port 3000)
cd /d "%~dp0\frontend"

echo ================================
echo  OpsMind Frontend
echo  http://localhost:3000
echo ================================
echo.

npm run dev

pause
