@echo off
cd /d "%~dp0"
echo.
echo === CodeScout setup (run this once) ===
echo.
if not exist venv (
  echo Creating the project's Python space...
  python -m venv venv
)
echo Installing libraries (1-2 minutes)...
call venv\Scripts\activate
python -m pip install -q -r requirements.txt
echo.
if exist .env (
  echo A .env file already exists, so your keys are kept.
) else (
  echo Now your keys. Right-click to paste, then press Enter.
  set /p OPENROUTER=Paste your OpenRouter key: 
  set /p GITHUB=Paste your GitHub token: 
  >.env echo OPENROUTER_API_KEY=%OPENROUTER%
  >>.env echo GITHUB_TOKEN=%GITHUB%
  echo Keys saved.
)
echo.
echo Setup finished. Now double-click start.bat
pause
