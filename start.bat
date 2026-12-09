@echo off
cd /d "%~dp0"
call venv\Scripts\activate
echo Starting CodeScout... your browser will open at http://127.0.0.1:5000
echo (Close this window to stop it.)
python app.py
pause
