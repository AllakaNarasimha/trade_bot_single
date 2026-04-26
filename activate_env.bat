@echo off
REM ============================================================================
REM Activate Python Virtual Environment
REM ============================================================================
REM Use this to activate the environment for manual testing/development
REM ============================================================================

echo.
echo Activating virtual environment...
echo.

if exist "venv\Scripts\activate.bat" (
    call venv\Scripts\activate.bat
    echo [OK] Virtual environment activated
    echo.
    echo You can now run Python commands in this environment
    echo To run the app: python app_starter.py
    echo To deactivate: deactivate
    echo.
) else (
    echo ERROR: Virtual environment not found!
    echo Please run setup_and_run.bat first to create the environment
    echo.
    pause
    exit /b 1
)

REM Keep the command prompt open
cmd /k
