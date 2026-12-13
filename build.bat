@echo off
REM Recompila la app a partir de router_gui.py
REM Uso: doble clic. Requiere Python 3 con tkinter y PyInstaller.
setlocal
cd /d "%~dp0"

echo === Comprobando Python ===
py -3.12 --version >nul 2>&1
if errorlevel 1 (
    echo No encuentro el lanzador "py -3.12". Ajusta esta linea al Python que tengas.
    pause
    exit /b 1
)

echo === Generando icono ===
py -3.12 make_icon.py
if errorlevel 1 goto :err

echo === Compilando ===
py -3.12 -m PyInstaller --noconfirm --clean --onedir --windowed ^
    --name llama-router ^
    --icon "%~dp0icon.ico" ^
    --distpath "%~dp0dist" ^
    --workpath "%~dp0build" ^
    --specpath "%~dp0" ^
    "%~dp0router_gui.py"
if errorlevel 1 goto :err

echo === Copiando traducciones al paquete ===
xcopy /E /I /Y "%~dp0lang" "%~dp0dist\llama-router\lang" >nul
if errorlevel 1 goto :err

echo === Copiando a la carpeta de la aplicacion ===
xcopy /E /I /Y "%~dp0dist\llama-router" "%~dp0..\llama-router" >nul
if errorlevel 1 goto :err

echo.
echo Hecho: ..\llama-router\llama-router.exe
pause
exit /b 0

:err
echo.
echo FALLO la compilacion. Revisa los mensajes de arriba.
pause
exit /b 1
