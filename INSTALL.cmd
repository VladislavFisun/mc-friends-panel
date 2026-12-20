@echo off
setlocal
cd /d "%~dp0" || exit /b 1
python -X utf8 setup_poc.py --local
if errorlevel 1 (
    echo Installation failed. See the error above.
    pause
    exit /b 1
)
echo Installation complete. See README.md.
pause
