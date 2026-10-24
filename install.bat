@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Install Python 3.12 from python.org with the Python Launcher, then run this file again.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" py -3.12 -m venv .venv
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -e . --no-deps
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m drawbot phase2-prepare
if errorlevel 1 goto failed
if exist "reports\phase2\model.pkl" (
  .venv\Scripts\python.exe -m drawbot phase2-train
) else (
  .venv\Scripts\python.exe -m drawbot phase2-evaluate
)
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pytest -q
if errorlevel 1 goto failed
echo DrawBot installed. Open start.bat to run the dashboard.
pause
exit /b 0
:failed
echo Setup failed. Keep this window open and read the message above.
pause
exit /b 1
