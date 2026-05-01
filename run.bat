@echo off
setlocal

echo.
echo  ============================================
echo   Particle Music Visualizer
echo  ============================================
echo.

:: ── Check Python ────────────────────────────────────────────────────────────
where python >nul 2>&1
if errorlevel 1 (
    echo  ERROR: Python not found. Install Python 3.10+ and add it to PATH.
    echo  Download: https://www.python.org/downloads/
    pause
    exit /b 1
)

:: ── Create venv if missing ───────────────────────────────────────────────────
if not exist "venv\Scripts\python.exe" (
    echo  First run — setting up virtual environment...
    python -m venv venv
    if errorlevel 1 (
        echo  ERROR: Could not create virtual environment.
        pause
        exit /b 1
    )
    echo  Installing dependencies ^(this takes a minute^)...
    call venv\Scripts\activate.bat
    pip install -r requirements.txt --quiet
    if errorlevel 1 (
        echo  ERROR: pip install failed. Check requirements.txt and your internet connection.
        pause
        exit /b 1
    )
    echo  Setup complete!
    echo.
) else (
    call venv\Scripts\activate.bat
)

:: ── Choose interface ──────────────────────────────────────────────────────────
echo  How would you like to launch?
echo.
echo    [1]  Node UI  ^(web browser — recommended^)
echo    [2]  Terminal  ^(classic pipeline^)
echo.
set /p CHOICE="  Enter 1 or 2: "

if "%CHOICE%"=="2" (
    python pipeline.py
) else (
    python server.py
)

endlocal
