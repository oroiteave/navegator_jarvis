@echo off
cd /d "%~dp0"
echo Creando entorno de Python...
py -3.12 -m venv .venv 2>nul || python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt || goto :error
echo Descargando modelos de palabra clave (espanol ~40 MB)...
python jarvis.py --descargar-modelos || goto :error
echo.
echo Listo. Ejecuta iniciar.bat
pause
exit /b 0
:error
echo.
echo Hubo un error en la instalacion. Revisa los mensajes de arriba.
pause
exit /b 1
