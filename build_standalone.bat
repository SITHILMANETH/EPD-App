@echo off
cd /d "%~dp0"
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name PM2100_Meter_Reader ^
  --add-data "pm2100\config.json;." ^
  --collect-all tkinterdnd2 ^
  pm2100\desktop_app.py
if errorlevel 1 pause
