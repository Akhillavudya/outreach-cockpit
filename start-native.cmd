@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUNBUFFERED=1"

if not exist ".venv\Scripts\python.exe" (
    echo Missing Python environment. Complete the native setup first.
    exit /b 1
)
if not exist "data\leads.db" (
    echo Existing database not found. Check the project folder before continuing.
    exit /b 1
)
if not exist "cockpit\static\index.html" (
    echo Frontend missing. Build the ui folder first.
    exit /b 1
)
if not exist "cockpit\static\assets" (
    echo Frontend assets missing. Build the ui folder first.
    exit /b 1
)

for %%D in ("data\runs" "data\cache" "output" "backups\config") do (
    if not exist "%%~D" mkdir "%%~D"
    if not exist "%%~D" exit /b 1
)

".venv\Scripts\python.exe" -m cockpit.migrate
if errorlevel 1 exit /b 1

".venv\Scripts\python.exe" -m uvicorn cockpit.app:app --host 127.0.0.1 --port 8000
exit /b %errorlevel%
