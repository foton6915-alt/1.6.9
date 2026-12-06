@echo off
cd /d "%~dp0"
echo === AI Gaming Clips: installation ===
set PY=
where py >nul 2>nul
if not errorlevel 1 set PY=py -3
if "%PY%"=="" (
  where python >nul 2>nul
  if not errorlevel 1 set PY=python
)
if "%PY%"=="" (
  echo Python was not found.
  echo Install Python 3.10 or newer from python.org and tick Add Python to PATH.
  echo Then run install.bat again.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv
  if errorlevel 1 (
    echo Could not create the virtual environment.
    pause
    exit /b 1
  )
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo Package installation failed. Check the internet connection and try again.
  pause
  exit /b 1
)
if not exist "ffmpeg\bin\ffmpeg.exe" (
  echo.
  echo WARNING: ffmpeg\bin\ffmpeg.exe was not found.
  echo Put ffmpeg.exe into the ffmpeg\bin folder, otherwise recording will not start.
)
echo.
echo Done. Start the program with run.bat
pause
