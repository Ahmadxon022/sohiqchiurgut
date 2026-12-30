@echo off
title Sohiqchiurgut Server & Bot
cd /d "%~dp0"
set PYTHONPATH=backend
echo Starting Sohiqchiurgut on http://localhost:8001 ...
".venv\Scripts\uvicorn.exe" app.main:app --host 0.0.0.0 --port 8001
pause
