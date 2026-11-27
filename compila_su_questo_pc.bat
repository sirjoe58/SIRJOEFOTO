@echo off
rem Compila SirJoe Foto direttamente sul PC (serve Python 3.11 e Inno Setup 6)
cd /d "%~dp0"
python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt pyinstaller==6.11.1
pyinstaller --noconfirm SirJoeFoto.spec
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" (
  "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" installer\SirJoeFoto.iss
  echo.
  echo Installer pronto nella cartella dist
) else (
  echo.
  echo Inno Setup non trovato: l'app pronta e' in dist\SirJoeFoto\SirJoeFoto.exe
)
pause
