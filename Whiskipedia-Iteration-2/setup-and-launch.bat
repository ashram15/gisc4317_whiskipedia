@echo off
setlocal EnableExtensions

title Whiskipedia Setup

rem ============================================================================
rem  Whiskipedia Windows Setup & Launcher
rem  1. Moves this project folder into %USERPROFILE%\<folder_name>
rem  2. Creates the Windows Python virtual environment (.venv) and installs deps
rem  3. Launches Whiskipedia (app.py)
rem  4. Focuses back to this command window and waits for a keypress to close
rem ============================================================================

if /I "%~1"=="--stage2" (
    set "SRC_DIR=%~2"
    set "DEST_DIR=%~3"
    goto :STAGE2
)

set "SRC_DIR=%~dp0"
if "%SRC_DIR:~-1%"=="\" set "SRC_DIR=%SRC_DIR:~0,-1%"
for %%I in ("%SRC_DIR%") do set "FOLDER_NAME=%%~nxI"
set "DEST_DIR=%USERPROFILE%\%FOLDER_NAME%"

if /I "%SRC_DIR%"=="%DEST_DIR%" (
    goto :SETUP_ENV
)

rem Copy this script to %TEMP% and hand off control so the source folder is not locked during the move.
set "RUNNER=%TEMP%\whiskipedia_setup_runner.bat"
copy /Y "%~f0" "%RUNNER%" >nul
if errorlevel 1 (
    echo [ERROR] Could not prepare temporary setup runner in %TEMP%.
    echo.
    echo Press any key to close this window...
    pause >nul
    exit /b 1
)

cd /d "%TEMP%"
"%RUNNER%" --stage2 "%SRC_DIR%" "%DEST_DIR%"

:STAGE2
echo ============================================================
echo   Whiskipedia Setup
echo ============================================================
echo.
echo Moving folder to:
echo   %DEST_DIR%
echo.

cd /d "%TEMP%"

if not exist "%DEST_DIR%" (
    move "%SRC_DIR%" "%DEST_DIR%" >nul 2>&1
)

if exist "%SRC_DIR%" (
    rem Fallback for cross-drive moves or when the destination folder already exists.
    robocopy "%SRC_DIR%" "%DEST_DIR%" /E /MOVE /R:2 /W:1 /NFL /NDL /NJH /NJS /NC /NS >nul
    if errorlevel 8 (
        echo [ERROR] Failed to move folder from:
        echo   %SRC_DIR%
        echo to:
        echo   %DEST_DIR%
        echo.
        echo Please make sure no files inside the folder are open and try again.
        echo.
        echo Press any key to close this window...
        pause >nul
        exit /b 1
    )
    if exist "%SRC_DIR%" rmdir /s /q "%SRC_DIR%" >nul 2>&1
)

echo Folder moved to %DEST_DIR%.
echo.

:SETUP_ENV
if /I "%SRC_DIR%"=="%DEST_DIR%" (
    echo ============================================================
    echo   Whiskipedia Setup
    echo ============================================================
    echo.
    echo Folder is already in:
    echo   %DEST_DIR%
    echo.
)

cd /d "%DEST_DIR%"
if errorlevel 1 (
    echo [ERROR] Could not open destination folder: %DEST_DIR%
    echo.
    echo Press any key to close this window...
    pause >nul
    exit /b 1
)

echo [1/3] Checking Python installation...
set "PY_CMD="
py -3 --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"
if not defined PY_CMD (
    python --version >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD (
    python3 --version >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python3"
)

if not defined PY_CMD (
    echo [ERROR] Python 3 was not found in PATH.
    echo Please install Python 3 from https://www.python.org/downloads/
    echo and check "Add python.exe to PATH", then run this file again.
    echo.
    echo Press any key to close this window...
    pause >nul
    exit /b 1
)

echo [2/3] Setting up virtual environment (.venv)...
if exist ".venv" (
    if not exist ".venv\Scripts\python.exe" (
        echo Removing incompatible virtual environment...
        rmdir /s /q ".venv"
    )
)

if not exist ".venv\Scripts\python.exe" (
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        echo.
        echo Press any key to close this window...
        pause >nul
        exit /b 1
    )
)

if exist "requirements.txt" (
    if not exist ".venv\.deps_installed" (
        echo Installing dependencies from requirements.txt...
        ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
        if errorlevel 1 (
            echo [ERROR] Failed to install dependencies.
            echo.
            echo Press any key to close this window...
            pause >nul
            exit /b 1
        )
        type nul > ".venv\.deps_installed"
    ) else (
        echo Virtual environment dependencies are already installed.
    )
)

echo.
echo [3/3] Opening Whiskipedia...
if exist ".venv\Scripts\pythonw.exe" (
    set "APP_PY=%DEST_DIR%\.venv\Scripts\pythonw.exe"
) else (
    set "APP_PY=%DEST_DIR%\.venv\Scripts\python.exe"
)

start "" /D "%DEST_DIR%" "%APP_PY%" "%DEST_DIR%\app.py"

rem Wait briefly for the Whiskipedia window to appear, then bring this command window back to focus.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $deadline = (Get-Date).AddSeconds(12); while ((Get-Date) -lt $deadline) { if (Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -like '*Whiskipedia*' -and $_.MainWindowTitle -notlike '*Setup*' }) { Start-Sleep -Milliseconds 400; break }; Start-Sleep -Milliseconds 250 }; $null = $ws.AppActivate('Whiskipedia Setup')" >nul 2>&1

echo.
echo ============================================================
echo   Whiskipedia has been set up and opened!
echo   Location: %DEST_DIR%
echo ============================================================
echo.
echo Press any key to close this window...
pause >nul

if /I "%~1"=="--stage2" (
    (goto) 2>nul & del "%~f0" >nul 2>&1
)
exit /b 0
