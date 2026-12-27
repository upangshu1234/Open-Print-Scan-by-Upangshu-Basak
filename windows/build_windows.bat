@echo off
setlocal
REM Build OpenPrintScan 2.1.0 for Windows x64 (Made by Upangshu Basak)
cd /d "%~dp0\.."

echo [1/3] Installing Python dependencies...
python -m pip install --upgrade pip
python -m pip install pillow customtkinter pywin32 pyinstaller

echo [2/3] Running unit tests...
python -m unittest discover -s tests -v
if errorlevel 1 exit /b 1

echo [3/3] Building OpenPrintScan-2.1.0-win64.exe...
pyinstaller --clean --noconfirm windows\openprintscan.spec
if errorlevel 1 exit /b 1

echo Done! Output: dist\OpenPrintScan-2.1.0-win64.exe
endlocal
