@echo off
title Viticultura de Precision - Sentinel-2 Open-Source

:: Forzar que el directorio de trabajo sea siempre la carpeta del proyecto
cd /d "%~dp0"

echo ====================================================================
echo   Plataforma de Analisis de Vegetacion y Vigor para Vinedos
echo   Stack 100%% Codigo Abierto con Sentinel-2 (Sin Google Cloud)
echo ====================================================================
echo.
echo [1/2] Iniciando componentes del sistema...
echo [2/2] Abriendo tu navegador web...
echo.
echo Presiona Ctrl+C en esta ventana para detener la aplicacion cuando termines.
echo ====================================================================
echo.

:: Ejecutar la aplicacion web con Streamlit
"venv\Scripts\python.exe" -u -m streamlit run src\app.py

pause
