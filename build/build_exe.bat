@echo off
rem Builds build\dist\YT Chrono Archive.exe. Python is needed on THIS PC only, not by people who run the .exe.
setlocal
cd /d "%~dp0.."
py -3 -m venv build\work\venv || python -m venv build\work\venv || goto :fail
set "PY=build\work\venv\Scripts\python.exe"
"%PY%" -m pip install -r requirements.txt pyinstaller || goto :fail
"%PY%" -m PyInstaller yt_chrono_archive_gui.py --noconfirm --clean --onefile --windowed ^
  --name "YT Chrono Archive" --icon "%CD%\assets\app_icon.ico" ^
  --distpath build\dist --workpath build\work\pyi --specpath build\work ^
  --paths "%CD%" --add-data "%CD%\assets:assets" ^
  --hidden-import yt_chrono_archive --hidden-import yt_chrono_updater --hidden-import photo_toolkit ^
  --hidden-import google_auth_httplib2 --hidden-import google_auth_oauthlib.flow ^
  --collect-submodules googleapiclient --collect-submodules google.auth ^
  --collect-data googleapiclient --collect-data certifi --collect-data google_auth_oauthlib ^
  --copy-metadata google-api-python-client --copy-metadata google-auth ^
  --copy-metadata google-auth-oauthlib --copy-metadata google-auth-httplib2 ^
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets ^
  --exclude-module PySide6.QtQuick --exclude-module PySide6.QtQml --exclude-module PySide6.QtPdf || goto :fail

echo Testing the .exe ...
start "" /wait "build\dist\YT Chrono Archive.exe" --selftest "%CD%\build\work\selftest-report.txt"
set "RESULT=%ERRORLEVEL%"
type build\work\selftest-report.txt
if not "%RESULT%"=="0" goto :fail
echo.
echo Done: %CD%\build\dist\YT Chrono Archive.exe
pause
exit /b 0

:fail
echo.
echo BUILD FAILED. Read the messages above.
pause
exit /b 1
