@echo off
REM Coach POV Switcher - double-click to run.
REM First run: installs Python 3.13 for this user if it's missing (via winget),
REM then the app's packages. After that it starts straight away.
setlocal
cd /d "%~dp0"
title Coach POV Switcher

if exist ".venv\Scripts\python.exe" goto run

set "PYEXE="
call :findpy
if not defined PYEXE call :installpy
if not defined PYEXE (
  echo.
  echo Could not find or install Python.
  echo Install Python 3.13 from https://www.python.org/downloads/windows/
  echo and tick "Add python.exe to PATH", then run this again.
  echo.
  pause
  exit /b 1
)
echo Setting up the app (first run only, about a minute)...
"%PYEXE%" -m venv .venv
if errorlevel 1 (
  echo Could not create the app environment.
  pause
  exit /b 1
)

:run
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo.
  echo Could not install the app's packages. Is this PC online?
  pause
  exit /b 1
)
".venv\Scripts\python.exe" pov_switcher.py %*
if errorlevel 1 pause
exit /b 0


:findpy
REM Supported: Python 3.11-3.13. Skips the Microsoft Store "python" shortcut.
for %%V in (3.13 3.12 3.11) do (
  if not defined PYEXE (
    for /f "delims=" %%P in ('py -%%V -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%P"
  )
)
for %%D in (Python313 Python312 Python311) do (
  if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\%%D\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\%%D\python.exe"
  if not defined PYEXE if exist "%ProgramFiles%\%%D\python.exe" set "PYEXE=%ProgramFiles%\%%D\python.exe"
)
exit /b 0

:installpy
where winget >nul 2>nul
if errorlevel 1 exit /b 0
echo Python is not installed. Installing Python 3.13 for this user (one time, 1-2 minutes)...
winget install -e --id Python.Python.3.13 --scope user --silent --accept-package-agreements --accept-source-agreements
call :findpy
exit /b 0
