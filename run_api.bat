@echo off
rem 启动 OpsMind FastAPI 后端（开发模式）
cd /d "%~dp0"
uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000
