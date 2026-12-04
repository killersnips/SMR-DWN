@echo off
cd /d "%~dp0"
py -3 -m pip install --upgrade -r requirements.txt
if errorlevel 1 (
  echo Не удалось установить зависимости. Проверьте Python и интернет.
  pause
  exit /b 1
)
py -3 main.py
if errorlevel 1 pause
