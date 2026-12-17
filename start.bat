@echo off
rem Double-click on Windows: updates the code, installs what is needed the first
rem time, and opens the liner-wear app in the browser.
cd /d "%~dp0"
git pull --ff-only 2>nul || echo (could not update the code with git pull; using the local copy)
if not exist .venv\Scripts\python.exe (
  echo First start: setting up ^(a few minutes^)...
  py -3 -m venv .venv 2>nul || python -m venv .venv || (echo Python 3.10+ is needed: https://www.python.org/downloads/ & pause & exit /b 1)
)
.venv\Scripts\python.exe -m pip install -q --upgrade pip >nul
.venv\Scripts\python.exe -m pip install -q -e . || (echo Installing the requirements failed & pause & exit /b 1)
.venv\Scripts\python.exe -m liner_wear.cli app %*
pause
