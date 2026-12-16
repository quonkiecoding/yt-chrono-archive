@echo off
rem Builds "YT Chrono Archive.exe" into the build\ folder. Temporary files go to %TEMP%.
setlocal
cd /d "%~dp0"
set "ROOT=%CD%"
set "WORK=%TEMP%\ytca-build"
set "VPY=%WORK%\venv\Scripts\python.exe"

set "PY=py -3"
%PY% --version >nul 2>&1 || set "PY=python"
%PY% --version >nul 2>&1 || (echo Python 3.10 or newer was not found. & goto :fail)

if not exist "%VPY%" %PY% -m venv "%WORK%\venv" || goto :fail
"%VPY%" -m pip install --disable-pip-version-check -r requirements.txt pyinstaller || goto :fail

"%VPY%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "YT Chrono Archive" ^
  --icon "%ROOT%\assets\app_icon.ico" ^
  --add-data "%ROOT%\assets;assets" ^
  --paths "%ROOT%" ^
  --copy-metadata google-api-python-client ^
  --copy-metadata google-auth ^
  --copy-metadata google-auth-oauthlib ^
  --copy-metadata google-auth-httplib2 ^
  --copy-metadata PySide6 ^
  --distpath "%ROOT%\build" ^
  --workpath "%WORK%\work" ^
  --specpath "%WORK%" ^
  yt_chrono_archive_gui.py || goto :fail

echo.
echo Done: "%ROOT%\build\YT Chrono Archive.exe"
pause
exit /b 0

:fail
echo.
echo Build failed. See the messages above.
pause
exit /b 1
