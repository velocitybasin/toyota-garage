@echo off
rem Builds the folder "dist\Toyota Garage" (Toyota Garage.exe and its app files).  Needs Python 3.11+ from python.org ("py" launcher).
cd /d "%~dp0"
if not exist .venv py -3 -m venv .venv || goto :error
call .venv\Scripts\activate.bat || goto :error
python -m pip install --upgrade pip >nul
python -m pip install -r requirements.txt || goto :error
python make_icon.py || goto :error
pyinstaller --noconfirm --clean ToyotaManuals.spec || goto :error
echo.
echo Built: %~dp0dist\Toyota Garage\Toyota Garage.exe
goto :eof
:error
echo Build failed.
exit /b 1
