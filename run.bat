@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found. Running setup first...
    echo.
    call setup.bat
    if %errorlevel% neq 0 exit /b 1
)

call .venv\Scripts\activate.bat
start "" pythonw app.py
