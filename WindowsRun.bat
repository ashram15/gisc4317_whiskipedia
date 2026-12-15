@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "main.py" %*
    exit /b 0
)

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" "main.py" %*
    exit /b %ERRORLEVEL%
)

echo No .venv found. Run WindowsSetup.bat first.
pause
exit /b 1
