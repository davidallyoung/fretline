@echo off
setlocal
pushd "%~dp0" || exit /b 1
pwsh -NoProfile -File tools\Start.ps1 %*
if errorlevel 1 pause
popd
