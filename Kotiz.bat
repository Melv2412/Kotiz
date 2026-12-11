@echo off
title Kotiz
cd /d "%~dp0"
echo Kotiz demarre sur http://127.0.0.1:8000/
echo Pour arreter, fermez cette fenetre.
echo.
python manage.py migrate --noinput
start "" cmd /c "timeout /t 3 /nobreak >nul & start http://127.0.0.1:8000/"
python manage.py runserver 127.0.0.1:8000
pause
