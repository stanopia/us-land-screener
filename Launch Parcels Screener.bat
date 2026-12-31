@echo off
rem Double-click to open the raw-land screener dashboard (Windows).
rem KEEP THIS WINDOW OPEN while you use the app: it is the server. Close it to quit.
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul
if errorlevel 1 (
  echo uv is not installed. See docs\setup.md, then double-click this file again.
) else (
  uv run parcels ui
)
echo.
pause
