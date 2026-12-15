@echo off
rem Customer-facing React UI in the authorized Cosmic lab source checkout.
rem Presentation is separate from MSBOT_RELEASE and all existing runtime gates.
cd /d "%~dp0"
set MSBOT_CUSTOMER_UI=1
set MSBOT_LEGACY_QT_UI=0
set MSBOT_RELEASE=0
set MSBOT_LAB=1
set MSBOT_TEST_800X600=1
set "PYTHON_EXE=%~dp0.venv-ui\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=C:\GIT\MapleStoryFarmingBot\.venv-ui\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
  echo Customer UI launcher cannot find the VS Code UI Python environment.
  exit /b 1
)
"%PYTHON_EXE%" -m msbot.modern_app
