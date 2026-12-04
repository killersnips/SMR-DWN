@echo off
setlocal
cd /d "%~dp0"
py -3 -m pip install --upgrade -r requirements.txt
if errorlevel 1 exit /b 1
py -3 -m py_compile main.py
if errorlevel 1 exit /b 1
py -3 -m PyInstaller --noconfirm --clean --windowed --name SMR-DWN --collect-all yt_dlp --collect-all imageio_ffmpeg main.py
if errorlevel 1 exit /b 1
echo.
echo BUILD COMPLETE: dist\SMR-DWN\SMR-DWN.exe
echo Copy the entire dist\SMR-DWN folder to another PC.
pause
