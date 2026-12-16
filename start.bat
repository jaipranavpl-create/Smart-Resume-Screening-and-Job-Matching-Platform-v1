@echo off
rem Starts Pathway locally: the API (port 8000) and the website (port 5173), each in its own window.
rem Double-click this file, or run start.bat from any terminal. Close the two windows to stop.
title Pathway launcher
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Python environment not found. First-time setup, run in this folder:
  echo   python -m venv .venv
  echo   .venv\Scripts\python -m pip install -r backend\requirements-nlp.txt
  echo   npm.cmd install
  pause
  exit /b 1
)
if not exist "node_modules" (
  echo Frontend packages not found. Run: npm.cmd install
  pause
  exit /b 1
)

rem AI reviews need Ollama. The app still works without it, using rule-based reviews.
curl -s -m 2 http://localhost:11434/api/version >nul 2>&1
if errorlevel 1 (
  echo Ollama is not running: AI reviews will use the rule-based fallback.
  echo Start the Ollama app from the Start menu if you want AI reviews.
  echo.
)

start "Pathway API (port 8000)" cmd /k ".venv\Scripts\python.exe -m uvicorn backend.app.main:app --port 8000"
start "Pathway website (port 5173)" cmd /k "npm.cmd run dev -- --host 127.0.0.1"

echo Waiting for the API to load its language models (first start can take a minute)...
:wait
timeout /t 3 /nobreak >nul
curl -s -m 2 http://127.0.0.1:8000/api/health >nul 2>&1
if errorlevel 1 goto wait

start "" http://127.0.0.1:5173
echo Pathway is running at http://127.0.0.1:5173
echo Close the "Pathway API" and "Pathway website" windows to stop it.
timeout /t 5 >nul
