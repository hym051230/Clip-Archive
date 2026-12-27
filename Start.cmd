@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || (
    echo Cannot open the Clip Archive folder.
    pause
    exit /b 1
)

set "PY=.venv\Scripts\python.exe"
set "PYW=.venv\Scripts\pythonw.exe"
set "CHECK=import sys; sys.exit(sys.version_info[:2] < (3, 9))"

if exist "%PY%" if exist "%PYW%" (
    "%PY%" -c "%CHECK%" >nul 2>&1
    if not errorlevel 1 goto dependencies
)

for %%P in ("py -3.14" "py -3" "python") do (
    %%~P -c "%CHECK%" >nul 2>&1
    if not errorlevel 1 (
        echo Creating the Clip Archive Python environment...
        %%~P -m venv .venv
        if not errorlevel 1 goto dependencies
    )
)
echo Could not create .venv. Install Python 3.9 or newer from
echo https://www.python.org/downloads/windows/ and run Start.cmd again.
echo Make sure the project folder is writable.
goto failed

:dependencies
"%PY%" -c "import sys, imageio_ffmpeg, cv2, numpy, av; sys.exit(imageio_ffmpeg.__version__ != '0.6.0')" >nul 2>&1
if errorlevel 1 (
    echo Installing Clip Archive dependencies...
    "%PY%" -m pip install --disable-pip-version-check -r requirements.txt
    if errorlevel 1 (
        echo Installation failed. Check your internet connection and retry.
        goto failed
    )
)

"%PY%" -c "import app"
if errorlevel 1 (
    echo Could not load Clip Archive. Check the error above and use 64-bit Python.
    goto failed
)
start "" "%PYW%" "app.py"
if errorlevel 1 goto failed
popd
exit /b 0

:failed
popd
pause
exit /b 1
