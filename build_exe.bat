@echo off
setlocal
title Build Drop.exe
cd /d "%~dp0"

echo.
echo  === Building Drop.exe ===
echo.

rem ---- 1. Find Python 3.11+ -------------------------------------------------
set "PY="
where py >nul 2>nul && (py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>nul && set "PY=py -3")
if not defined PY (
  where python >nul 2>nul && (python -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>nul && set "PY=python")
)
if not defined PY (
  echo  Python 3.11 or newer was not found.
  echo  Install it from https://www.python.org/downloads/
  echo  and tick "Add python.exe to PATH" during setup. Then run this file again.
  echo.
  pause
  exit /b 1
)
for /f "delims=" %%v in ('%PY% -c "import sys; print(sys.version.split()[0])"') do echo  Using Python %%v

rem ---- 2. Virtual environment + dependencies ---------------------------------
if not exist ".venv\Scripts\python.exe" (
  echo  Creating virtual environment...
  %PY% -m venv .venv || goto :fail
)
set "VPY=.venv\Scripts\python.exe"
echo  Installing dependencies (first time takes a minute)...
"%VPY%" -m pip install --disable-pip-version-check -q --upgrade pip || goto :fail
"%VPY%" -m pip install --disable-pip-version-check -q -r requirements.txt pyinstaller==6.22.3 || goto :fail

rem ---- 3. Build ---------------------------------------------------------------
echo  Building (about 1-2 minutes)...
"%VPY%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name Drop ^
  --icon assets\drop.ico ^
  --add-data "drop\static;drop\static" ^
  --hidden-import pystray._win32 ^
  --collect-submodules segno ^
  run.py || goto :fail

rem ---- 4. Done ----------------------------------------------------------------
echo.
echo  Done!  Your app is here:
echo     %CD%\dist\Drop.exe
echo.
echo  Double-click Drop.exe to start. Copy it anywhere you like.
echo.
pause
exit /b 0

:fail
echo.
echo  Build failed. Scroll up to see the error.
pause
exit /b 1
