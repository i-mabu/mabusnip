@echo off
setlocal
cd /d %~dp0
if not exist .venv\Scripts\python.exe (
  py -3.12 -m venv .venv || python -m venv .venv
)
.venv\Scripts\python.exe -c "import PySide6, PIL" 2>nul || (
  .venv\Scripts\python.exe -m pip install --upgrade pip
  .venv\Scripts\python.exe -m pip install -r requirements.txt
)
start "" .venv\Scripts\pythonw.exe src\mabusnip.py --background
endlocal
