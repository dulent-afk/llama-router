@echo off
REM Publica este proyecto en GitHub. Doble clic y sigue las indicaciones.
setlocal
cd /d "%~dp0"

echo ============================================
echo   Publicar llama-router en GitHub
echo ============================================
echo.

if not exist ".git" (
    echo ERROR: esta carpeta no es un repositorio git.
    pause
    exit /b 1
)

echo Crea antes el repositorio VACIO en https://github.com/new
echo (sin README, sin .gitignore, sin licencia).
echo.
set /p URL=URL del repositorio (https://github.com/USUARIO/REPO.git): 
if "%URL%"=="" (
    echo Falta la URL.
    pause
    exit /b 1
)

set /p EMAIL=Email para los commits [ENTER = noreply]: 
if "%EMAIL%"=="" set EMAIL=%USERNAME%@users.noreply.github.com

git config user.name "Juanjo"
git config user.email "%EMAIL%"

echo.
echo === Preparando commit ===
git add -A
git commit -m "llama-router: GUI para el router de llama.cpp" 2>nul
if errorlevel 1 echo (no habia cambios nuevos que commitear)

echo.
echo === Configurando remoto ===
git remote remove origin 2>nul
git remote add origin "%URL%"
git branch -M main

echo.
echo === Subiendo ===
git push -u origin main
if errorlevel 1 (
    echo.
    echo FALLO el push. Lo mas comun:
    echo   - El repositorio no existe o la URL no es correcta.
    echo   - No has iniciado sesion: se abrira una ventana del navegador
    echo     del Credential Manager de Git; inicia sesion y reintenta.
    pause
    exit /b 1
)

echo.
echo ============================================
echo   Listo. Repositorio publicado.
echo ============================================
pause
