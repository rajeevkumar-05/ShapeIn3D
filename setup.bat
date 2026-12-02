@echo off
setlocal EnableExtensions
rem ShapeIn3D setup (Windows). Needs no administrator rights.
rem 1. Go to this script's folder.
cd /d "%~dp0"
if errorlevel 1 (
  echo Cannot open the folder of this script.
  exit /b 1
)

rem 2. Find Python 3.12 or later. The Microsoft Store alias fails the version test.
set "PYCMD="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
if not errorlevel 1 set "PYCMD=py -3"
if not defined PYCMD (
  python -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
  if not errorlevel 1 set "PYCMD=python"
)
if not defined PYCMD (
  python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
  if not errorlevel 1 set "PYCMD=python3"
)
if not defined PYCMD (
  echo Python 3.12 or later is needed: get it from https://www.python.org/downloads/ and run this script again.
  exit /b 1
)

rem 3. Create .venv when it has no Python, otherwise reuse it.
if not exist ".venv\Scripts\python.exe" (
  %PYCMD% -m venv .venv
  if errorlevel 1 (
    echo Could not create the .venv folder. Check that Python 3.12 or later is installed correctly.
    exit /b 1
  )
)
if not exist ".venv\_logs" mkdir ".venv\_logs"

rem 4. Install the SDK. pip's output goes to .venv\_logs\setup.log.
".venv\Scripts\python.exe" -m pip install -e "packages/shapein3d-sdk[geometry-mesh]" > ".venv\_logs\setup.log" 2>&1
if errorlevel 1 (
  echo The install failed. See .venv\_logs\setup.log for the reason.
  exit /b 1
)

rem 5. Check that the design engine works.
".venv\Scripts\python.exe" my_apps\MoldAndMagic\main.py --check-engine
if errorlevel 1 (
  echo The design engine check failed. See .venv\_logs\setup.log and the line above.
  exit /b 1
)

rem 6. Check for uv (uvx, for the Fetch server) and Node.js (npx, for Context7 and thingfinder).
where uvx >nul 2>nul
if errorlevel 1 echo uv is missing (needed for the Fetch server): install it from https://docs.astral.sh/uv/getting-started/installation/
where npx >nul 2>nul
if errorlevel 1 echo Node.js is missing (needed for Context7 and thingfinder): install it from https://nodejs.org/en/download

rem 7. Say what to do next.
echo Setup is done. Next: open this folder in Kiro; Mold ^& Magic starts by itself. To start it by hand: .venv\Scripts\python.exe my_apps\MoldAndMagic\main.py
endlocal
exit /b 0
