@echo off
setlocal
cd /d %~dp0
if not exist .venv\Scripts\python.exe (
  py -3.12 -m venv .venv || python -m venv .venv
)
.venv\Scripts\python.exe -c "import PIL, PySide6" 2>nul
if errorlevel 1 (
  echo Installing dependencies...
  .venv\Scripts\python.exe -m pip install --upgrade pip
  .venv\Scripts\python.exe -m pip install -r requirements.txt
  .venv\Scripts\python.exe -c "import PIL, PySide6"
  if errorlevel 1 (
    echo.
    echo Failed to install dependencies. See the error above.
    pause
    exit /b 1
  )
)
.venv\Scripts\pythonw.exe src\mabusnip.py 2> mabusnip-error.log
endlocal
