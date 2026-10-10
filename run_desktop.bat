@echo off
setlocal
set "ROOT=%~dp0"
pushd "%ROOT%desktop"
if not exist "node_modules\electron\cli.js" (
  echo OpsMind Desktop dependency is missing.
  echo Run: cd /d "%ROOT%desktop" ^&^& npm install
  pause
  popd
  exit /b 1
)
if not exist "node_modules\electron\dist\electron.exe" (
  echo Electron binary is missing or incomplete.
  echo Run: cd /d "%ROOT%desktop" ^&^& npm install
  pause
  popd
  exit /b 1
)
call npm.cmd run start
set "RESULT=%ERRORLEVEL%"
popd
exit /b %RESULT%
