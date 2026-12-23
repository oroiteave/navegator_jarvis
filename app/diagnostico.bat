@echo off
cd /d "%~dp0"
echo Diagnostico del microfono de Jarvis
echo Uso: diagnostico.bat            (prueba el microfono de CLAVES.env)
echo      diagnostico.bat 2          (prueba el microfono numero 2)
".venv\Scripts\python.exe" jarvis.py --diagnostico %1
pause
