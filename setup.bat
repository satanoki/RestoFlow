@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    python -c "import sys; sys.exit(sys.version_info[:2] != (3, 10))"
    if errorlevel 1 (
        echo Python 3.10 must be available as python in PATH.
        exit /b 1
    )
    python -m venv .venv || exit /b 1
)
".venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info[:2] != (3, 10))" || exit /b 1
where npm.cmd >nul 2>nul || (
    echo Node.js and npm must be available in PATH.
    exit /b 1
)
".venv\Scripts\python.exe" -m pip --disable-pip-version-check install -r backend\requirements.txt || exit /b 1
pushd frontend || exit /b 1
call npm.cmd ci --no-fund --cache ..\.npm-cache
if errorlevel 1 (
    popd
    exit /b 1
)
call npm.cmd run build
set "RESTOFLOW_NPM_EXIT=%errorlevel%"
popd
if not "%RESTOFLOW_NPM_EXIT%"=="0" exit /b %RESTOFLOW_NPM_EXIT%

".venv\Scripts\python.exe" backend\manage.py migrate --noinput || exit /b 1
".venv\Scripts\python.exe" backend\manage.py seed_demo || exit /b 1
echo Setup complete. Run start.bat.
