@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>&1
if %ERRORLEVEL%==0 (
    set "PY=py -3"
) else (
    where python >nul 2>&1
    if %ERRORLEVEL%==0 (
        set "PY=python"
    ) else (
        echo Error: Python 3.10 or newer not found on PATH.
        pause
        exit /b 1
    )
)

%PY% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if not %ERRORLEVEL%==0 (
    echo Error: Python 3.10 or newer is required.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo == creating .venv
    %PY% -m venv .venv
)

echo == installing requirements
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt

echo == creating Whiskipedia shortcut
powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut('%CD%\Whiskipedia.lnk'); $s.TargetPath = '%CD%\.venv\Scripts\pythonw.exe'; $s.Arguments = '\"%CD%\main.py\"'; $s.WorkingDirectory = '%CD%'; $s.IconLocation = '%CD%\icons\whiskipedia.ico'; $s.Save()" >nul 2>&1

echo.
echo Done. Start Whiskipedia by double-clicking Whiskipedia.lnk or WindowsRun.bat.
pause
