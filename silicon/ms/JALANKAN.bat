@echo off
rem Kit ulangan papan Dabao: semak Python, pasang pyserial, jalankan replay.py, buka keputusan.
cd /d "%~dp0"
python --version >nul 2>nul
if errorlevel 1 (
  echo Python belum dipasang. Buka Microsoft Store, cari "Python 3.12", tekan Dapatkan/Get,
  echo kemudian klik dua kali JALANKAN.bat sekali lagi.
  pause
  exit /b 2
)
python -c "import serial" >nul 2>nul || python -m pip install --user pyserial
echo Menjalankan ujian pada papan. Jangan cabut kabel. Ctrl-C untuk berhenti (papan tetap dikosongkan).
python replay.py %*
set RC=%ERRORLEVEL%
echo.
if "%RC%"=="0" echo Siap: semua bacaan sama dengan RTL.
if "%RC%"=="1" echo Siap: ada bacaan berbeza (dapatan). Kirim fail .json dan .txt dalam folder results.
if "%RC%"=="2" echo Papan tidak dijumpai atau kabel tercabut. Sambung semula dan cuba lagi.
if "%RC%"=="3" echo Firmware lama: kemas kini ke firmware RASMI dabao-console v0.10.2 atau lebih baharu.
if "%RC%"=="130" echo Dihentikan. Papan sudah dikosongkan.
for /f "delims=" %%f in ('dir /b /o-d results\*.txt 2^>nul') do (
  start "" "results\%%f"
  goto dibuka
)
:dibuka
pause
exit /b %RC%
