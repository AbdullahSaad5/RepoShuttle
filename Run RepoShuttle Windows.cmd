@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Run RepoShuttle.ps1" %*
set "COPIER_EXIT=%ERRORLEVEL%"
echo.
if not "%COPIER_EXIT%"=="0" (
  echo The tool stopped with an error. Review the message above.
)
pause
exit /b %COPIER_EXIT%
