@echo off
chcp 65001 >nul
title NormaGenie - Serveur RAG
cd /d "%~dp0"

echo ============================================
echo   NormaGenie - Demarrage de la demo RAG
echo ============================================
echo.

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERREUR] Python n'est pas installe ou pas dans le PATH.
    echo Installez Python 3.10+ depuis https://www.python.org/downloads/
    echo Pensez a cocher "Add Python to PATH" lors de l'installation.
    pause
    exit /b 1
)

if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
    )
    echo [ATTENTION] Le fichier .env vient d'etre cree.
    echo Ouvrez .env et mettez votre cle GROQ_API_KEY avant de continuer.
    notepad ".env"
)

echo Verification des dependances Python...
python -c "import flask, flask_cors, sklearn, dotenv, requests, pypdf" >nul 2>nul
if %errorlevel% neq 0 (
    echo Installation des dependances requises...
    pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo [ERREUR] Echec de l'installation des dependances.
        pause
        exit /b 1
    )
)

echo.
echo Lancement du serveur sur http://localhost:5000 ...
echo (Ne fermez pas cette fenetre pendant la demo)
echo.
start "" "http://localhost:5000"
python app.py
pause
