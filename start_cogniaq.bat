@echo off
rem Starts CognIAQ on this PC and opens it in the browser.
title CognIAQ
pushd "%~dp0"
set "PY=python"
where python >nul 2>nul || set "PY=py"
"%PY%" --version >nul 2>nul
if errorlevel 1 (
  echo Python 3.10 or newer is needed: https://www.python.org/downloads/
  pause
  exit /b 1
)
"%PY%" -c "import fastapi, uvicorn, paho.mqtt, serial" >nul 2>nul
if errorlevel 1 (
  echo First start: installing the required packages...
  "%PY%" -m pip install -r requirements.txt
  if errorlevel 1 ( pause & exit /b 1 )
)
if not defined COGNIAQ_NO_BROWSER start "" /min cmd /c "ping -n 4 127.0.0.1 >nul & start http://127.0.0.1:8077"
echo CognIAQ runs at http://127.0.0.1:8077   Close this window or press Ctrl+C to stop it.
"%PY%" backend\server.py
popd
if not defined COGNIAQ_NO_BROWSER pause
