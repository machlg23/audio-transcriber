@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   Transcript Generator - Dependency Check
echo ============================================
echo.

:: ── Python ───────────────────────────────────
echo [1/4] Checking Python...
where python >nul 2>nul
if %errorlevel% neq 0 (
    echo  [X] Python is NOT installed or not in PATH.
    echo      Please install Python 3.8+ from https://www.python.org
    echo      Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)
for /f "tokens=*" %%v in ('python --version 2^>^&1') do set PYVER=%%v
echo  [OK] %PYVER%

:: ── FFmpeg ───────────────────────────────────
echo.
echo [2/4] Checking FFmpeg...
where ffmpeg >nul 2>nul
if %errorlevel% neq 0 (
    echo  [X] FFmpeg is NOT installed or not in PATH.
    echo      Attempting to install via winget...
    where winget >nul 2>nul
    if %errorlevel% neq 0 (
        echo  [X] winget not available. Please install FFmpeg manually:
        echo      https://ffmpeg.org/download.html
        pause
        exit /b 1
    )
    winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements
    if %errorlevel% neq 0 (
        echo  [X] FFmpeg installation failed. Please install manually.
        pause
        exit /b 1
    )
    echo  [OK] FFmpeg installed. You may need to restart your terminal for PATH to update.
) else (
    for /f "tokens=1-3" %%a in ('ffmpeg -version 2^>^&1') do (
        if "%%a"=="ffmpeg" echo  [OK] ffmpeg %%c
        goto :ffmpeg_done
    )
    :ffmpeg_done
)

:: ── Virtual Environment ──────────────────────
echo.
echo [3/4] Checking virtual environment...
if not exist ".venv" (
    echo  Creating virtual environment...
    python -m venv .venv
    if %errorlevel% neq 0 (
        echo  [X] Failed to create virtual environment.
        pause
        exit /b 1
    )
    echo  [OK] Virtual environment created.
) else (
    echo  [OK] Virtual environment exists.
)

:: ── Python Packages ──────────────────────────
echo.
echo [4/4] Checking Python packages...
call .venv\Scripts\activate.bat

set MISSING=0
for /f "usebackq delims=" %%p in ("requirements.txt") do (
    set "PKG=%%p"
    setlocal enabledelayedexpansion
    :: Strip version specifiers for the import check
    for /f "tokens=1 delims=><=!" %%n in ("!PKG!") do set "NAME=%%n"
    pip show !NAME! >nul 2>nul
    if !errorlevel! neq 0 (
        echo  [X] Missing: !PKG!
        set MISSING=1
    ) else (
        echo  [OK] !NAME!
    )
    endlocal
)

echo.
echo Installing/updating all packages from requirements.txt...
pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo  [X] Package installation failed. Check the errors above.
    pause
    exit /b 1
)
echo  [OK] All packages installed.

:: ── API Key ──────────────────────────────────
echo.
echo ============================================
echo   Checking API Key...
echo ============================================
if defined DASHSCOPE_API_KEY (
    echo  [OK] DASHSCOPE_API_KEY environment variable is set.
) else (
    echo  [!] DASHSCOPE_API_KEY is not set.
    echo      You can set it now or enter it in the app later.
    set /p "APIKEY=  Enter your API key (or press Enter to skip): "
    if defined APIKEY (
        setx DASHSCOPE_API_KEY "%APIKEY%"
        echo  [OK] API key saved to environment variable.
    ) else (
        echo  Skipped. You can enter it in the app.
    )
)

echo.
echo ============================================
echo   All checks passed! Setup complete.
echo ============================================
echo.
echo  Run "run.bat" to start the application.
echo.
pause
