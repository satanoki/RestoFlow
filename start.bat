@echo off
setlocal
cd /d "%~dp0"

if /i "%~1"=="backend" goto backend
if not exist ".venv\Scripts\python.exe" goto missing
if not exist "backend\db.sqlite3" goto missing
if not exist "frontend\node_modules\.bin\vite.cmd" goto missing
if not exist "frontend\dist\index.html" goto missing

start "RestoFlow Django" "%ComSpec%" /k call "%~f0" backend
cd frontend || exit /b 1
call npm.cmd run preview -- --open
exit /b %errorlevel%

:backend
".venv\Scripts\python.exe" backend\manage.py runserver 127.0.0.1:8000 --noreload
exit /b %errorlevel%

:missing
echo Run setup.bat first.
exit /b 1
