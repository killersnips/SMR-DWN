@echo off
setlocal
cd /d "%~dp0"

py -3 -m pip install --upgrade -r requirements.txt
if errorlevel 1 exit /b 1

powershell -NoProfile -ExecutionPolicy Bypass -Command "$p='build_number.txt'; $n=[int](Get-Content -Raw $p) + 1; Set-Content -Path $p -Value $n -NoNewline -Encoding ascii; Write-Output $n"
if errorlevel 1 exit /b 1

py -3 -m py_compile main.py
if errorlevel 1 exit /b 1

py -3 -m PyInstaller --noconfirm --clean --windowed --name SMR-DWN --add-data "build_number.txt;." --collect-all yt_dlp --collect-all imageio_ffmpeg main.py
if errorlevel 1 exit /b 1

echo.
echo BUILD COMPLETE: dist\SMR-DWN\SMR-DWN.exe
echo Version number is shown in the application title.
echo Copy the entire dist\SMR-DWN folder to another PC.
pause
