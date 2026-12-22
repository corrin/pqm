@echo off
setlocal
cd /d "%~dp0"
set "python=%~dp0.venv\activity\Scripts\python.exe"
if exist "%~dp0.venv\activity\ready" goto run
set "runtime=%APPDATA%\uv\python\cpython-3.14-windows-x86_64-none\python.exe"
if exist "%runtime%" (
  "%runtime%" -m venv .venv\activity || exit /b 1
) else (
  py -3.12 -m venv .venv\activity || exit /b 1
)
"%python%" -m pip install "beeper-desktop-api>=5,<7" "httpx>=0.28,<1" "keyring>=25" || exit /b 1
type nul > .venv\activity\ready
:run
if /i "%~1"=="install" goto install
"%python%" -X utf8 activity.py %*
exit /b %errorlevel%
:install
"%python%" -X utf8 activity.py --only chrome --send || exit /b 1
echo In Beeper Desktop, open Settings - Developers and create a Desktop API token.
"%python%" -X utf8 activity.py --setup beeper || exit /b 1
"%python%" -X utf8 activity.py --only beeper --send || exit /b 1
powershell.exe -NoProfile -File "%~dp0schedule-activity.ps1" || exit /b 1
"%python%" -X utf8 activity.py status
