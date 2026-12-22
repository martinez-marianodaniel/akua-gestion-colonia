@echo off
setlocal
set "AKUA_PROFILE=produccion"
set "AKUA_HOST=127.0.0.1"
set "AKUA_PORT=8765"
set "AKUA_DATA_DIR=%LOCALAPPDATA%\AKUA\GestionColoniaPortfolio"
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Crea el entorno virtual e instala las dependencias segun el README.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m akua --abrir
if errorlevel 1 pause
