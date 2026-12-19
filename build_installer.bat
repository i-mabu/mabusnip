@echo off
setlocal
cd /d %~dp0
call build_windows.bat
if not exist dist\MabuSnip.exe (
  echo dist\MabuSnip.exe がありません
  pause
  exit /b 1
)
where ISCC >nul 2>nul
if errorlevel 1 (
  echo Inno Setup が見つかりません。https://jrsoftware.org/isinfo.php から入れてください。
  pause
  exit /b 1
)
ISCC installer\MabuSnip.iss
echo.
echo Built installer in dist\
pause
endlocal
