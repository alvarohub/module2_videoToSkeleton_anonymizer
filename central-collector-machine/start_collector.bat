@echo off
setlocal enabledelayedexpansion

:: ─────────────────────────────────────────────────────────────────────────────
:: start_collector.bat — Launch collector hub (WS router + UI) on Windows
:: ─────────────────────────────────────────────────────────────────────────────

cd /d "%~dp0"

:: Set interpreter precedence: COLLECTOR_PYTHON > PYTHON_EXE > default miniforge path
if defined COLLECTOR_PYTHON (
    set "PY_INTERPRETER=%COLLECTOR_PYTHON%"
) else if defined PYTHON_EXE (
    set "PY_INTERPRETER=%PYTHON_EXE%"
) else (
    set "PY_INTERPRETER=C:\Users\Victor\miniforge3\envs\robot_game_controller\python.exe"
)

if not exist "%PY_INTERPRETER%" (
    echo [ERROR] Python interpreter not found at:
    echo   "%PY_INTERPRETER%"
    echo Please set COLLECTOR_PYTHON or PYTHON_EXE environment variable to a valid python.exe.
    pause
    exit /b 1
)

set WS_PORT=9000
set UI_PORT=8090

echo.
echo =======================================================================
echo   Collector Hub Starting
echo =======================================================================
echo   Python Interpreter : %PY_INTERPRETER%
echo   WebSocket Router   : ws://localhost:%WS_PORT%
echo   Collector UI       : http://localhost:%UI_PORT%/collector.html
echo.
echo   For remote trackers (e.g. at 192.168.2.2), point them at:
echo     ws://192.168.2.1:%WS_PORT%
echo.
echo   Press Ctrl+C to stop the hub.
echo =======================================================================
echo.

:: Launch UI in default browser
start "" "http://localhost:%UI_PORT%/collector.html"

:: Start python hub.py
"%PY_INTERPRETER%" hub.py

if errorlevel 1 (
    echo.
    echo [ERROR] Collector hub stopped with error code %errorlevel%.
    pause
)
