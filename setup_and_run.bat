@echo off
REM ============================================================================
REM Python Environment Setup and App Starter
REM ============================================================================
REM This script automates the complete setup for app_starter.py
REM Can be copied to another desktop and run directly
REM ============================================================================

echo.
echo ========================================
echo Python Environment Setup
echo ========================================
echo.

REM Check if Python is installed
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not in PATH
    echo Please install Python from https://www.python.org/downloads/
    echo Make sure to check "Add Python to PATH" during installation
    pause
    exit /b 1
)

echo [OK] Python is installed
python --version

REM Set environment name
set VENV_NAME=venv
set VENV_PATH=%~dp0%VENV_NAME%

REM Check if virtual environment exists
if exist "%VENV_PATH%\Scripts\activate.bat" (
    echo.
    echo [INFO] Virtual environment already exists at: %VENV_PATH%
    echo [INFO] Skipping creation...
) else (
    echo.
    echo [STEP 1/4] Creating virtual environment...
    python -m venv %VENV_NAME%
    if errorlevel 1 (
        echo ERROR: Failed to create virtual environment
        pause
        exit /b 1
    )
    echo [OK] Virtual environment created
)

REM Activate virtual environment
echo.
echo [STEP 2/4] Activating virtual environment...
call %VENV_PATH%\Scripts\activate.bat
if errorlevel 1 (
    echo ERROR: Failed to activate virtual environment
    pause
    exit /b 1
)
echo [OK] Virtual environment activated

REM Upgrade pip
echo.
echo [STEP 3/4] Upgrading pip...
python -m pip install --upgrade pip
if errorlevel 1 (
    echo WARNING: Failed to upgrade pip, continuing anyway...
)

REM Install requirements
echo.
echo [STEP 4/4] Installing requirements...
if exist "%~dp0requirements.txt" (
    pip install -r requirements.txt
    if errorlevel 1 (
        echo ERROR: Failed to install requirements
        pause
        exit /b 1
    )
    echo [OK] Requirements installed successfully
) else (
    echo ERROR: requirements.txt not found in current directory
    pause
    exit /b 1
)

echo.
echo ========================================
echo Setup Complete!
echo ========================================
echo.
echo Virtual environment is ready at: %VENV_PATH%
echo.

REM Ask user if they want to run the app
echo Do you want to run app_starter.py now? (Y/N)
set /p RUN_APP=
if /i "%RUN_APP%"=="Y" (
    echo.
    echo ========================================
    echo Starting Application
    echo ========================================
    echo.
    python app_starter.py
) else (
    echo.
    echo To run the app later, use: run_app.bat
    echo To activate the environment manually, use: %VENV_PATH%\Scripts\activate.bat
)

echo.
pause
