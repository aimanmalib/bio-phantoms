@echo off
rem Run the board replay on Windows: checks for Python, installs pyserial for
rem this user if it is missing, runs replay.py, then opens the results file.
cd /d "%~dp0"
python --version >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Open the Microsoft Store, search for "Python 3.12",
  echo install it, then run this file again.
  pause
  exit /b 2
)
python -c "import serial" >nul 2>nul || python -m pip install --user pyserial
python replay.py %*
set RC=%ERRORLEVEL%
for /f "delims=" %%f in ('dir /b /o-d results\*.txt 2^>nul') do (
  start "" "results\%%f"
  goto opened
)
:opened
pause
exit /b %RC%
