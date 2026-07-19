@echo off
cd /d "%~dp0"
python -m pm2100
if errorlevel 1 pause
