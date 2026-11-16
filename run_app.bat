@echo off
title MOIL Manganese Intelligence - Digital Twin Launcher
echo =====================================================================
echo  MOIL Manganese Intelligence: AI-Powered Mining Digital Twin
echo  Starting FastAPI Backend (Port 8080) and React Frontend (Port 5173)...
echo =====================================================================

start "MOIL Digital Twin - Backend (FastAPI)" cmd /k "cd /d \"%~dp0\" && \"C:\Users\Victus\AppData\Local\Programs\Python\Python310\python.exe\" backend/app/main.py"

timeout /t 3 /nobreak >nul

start "MOIL Digital Twin - Frontend (Vite)" cmd /k "cd /d \"%~dp0frontend\" && npm run dev"

echo.
echo Both servers are launching in separate windows!
echo - Backend API:  http://127.0.0.1:8080/docs
echo - Web Portal:   http://localhost:5173
echo.
echo Opening browser...
timeout /t 2 /nobreak >nul
start http://localhost:5173

