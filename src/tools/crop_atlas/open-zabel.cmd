@echo off
cd /d "%~dp0"
python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8769/',timeout=2)" 2>nul
if not errorlevel 1 (
 start "" http://127.0.0.1:8769/
 exit /b
)
python zabel.py
pause
