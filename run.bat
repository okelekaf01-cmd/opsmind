@echo off
REM OpsMind Streamlit application startup script for Windows

echo Starting OpsMind Application...
echo Access the app at: http://localhost:8501
echo.

REM Use the absolute path to Python in the conda environment
D:\anaconda\envs\opmind\python.exe -m streamlit run src\main.py

pause
