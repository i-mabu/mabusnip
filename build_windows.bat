@echo off
setlocal
cd /d %~dp0
if not exist .venv\Scripts\python.exe (
  py -3.12 -m venv .venv || python -m venv .venv
)
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean MabuSnip.spec
if exist dist\MabuSnip.exe (
  powershell -NoProfile -Command "Compress-Archive -Force -Path dist\MabuSnip.exe,README.md,README.en.md -DestinationPath dist\MabuSnip-portable.zip"
  echo.
  echo Built: dist\MabuSnip.exe
  echo Portable: dist\MabuSnip-portable.zip
)
pause
endlocal
