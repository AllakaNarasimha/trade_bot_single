@echo off
REM ============================================================================
REM Quick App Runner
REM ============================================================================
REM Run this after setup_and_run.bat has been executed once
REM ============================================================================

echo.
echo Starting app_starter.py...
echo.

REM Activate virtual environment
call venv\Scripts\activate.bat

REM Run the application
python app_starter.py

pause
