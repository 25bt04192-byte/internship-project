@echo off
cd /d "%~dp0"
if not exist .venv python -m venv .venv || goto :fail
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt || goto :fail
flask --app app setup || goto :fail
start "" http://127.0.0.1:5000
flask --app app run
:fail
pause
