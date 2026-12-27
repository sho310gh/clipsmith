@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat python -m venv .venv
call .venv\Scripts\activate.bat
rem .deps_ok is a copy of the requirements that are installed: a new version of the list installs again
fc /b requirements.txt .venv\.deps_ok >nul 2>&1
if errorlevel 1 (
  echo Installing or updating dependencies, this can take a few minutes...
  python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
  if errorlevel 1 (
    echo Install failed - see the messages above.
    pause
    exit /b 1
  )
  copy /y requirements.txt .venv\.deps_ok >nul
)
echo ClipSmith: open http://127.0.0.1:5000 in your browser
python app.py
pause
