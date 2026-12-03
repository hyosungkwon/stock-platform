@echo off
cd /d "%~dp0"
python -m scripts.check_tickers %*
pause
