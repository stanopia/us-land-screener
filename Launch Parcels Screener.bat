@echo off
rem Double-click to open the raw-land screener dashboard (Windows).
rem The first time, it offers to install uv, the free tool that sets up Python.
rem KEEP THIS WINDOW OPEN while you use the app: it is the server. Close it to quit.
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"

if not exist pyproject.toml (
  echo The rest of the project is missing. If you opened this from inside the ZIP file,
  echo right-click the ZIP, choose Extract All, and double-click the extracted copy.
  goto end
)

where uv >nul 2>nul
if not errorlevel 1 goto start

echo First-time setup
echo.
echo This app needs uv, a free tool from astral.sh that sets up Python for it.
echo Setup downloads about 600 MB in total and takes a few minutes.
echo.
choice /c YN /m "Install uv now"
if errorlevel 2 (
  echo Nothing was installed.
  goto end
)
rem started from PowerShell 7, this variable would break the older powershell used here
set "PSModulePath="
powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex"
where uv >nul 2>nul
if errorlevel 1 (
  echo uv could not be installed. Check your internet connection and try again,
  echo or follow docs\setup.md.
  goto end
)

:start
echo Starting. The first start takes a few minutes. Keep this window open.
uv run parcels ui

:end
echo.
pause
