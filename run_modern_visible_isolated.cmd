@echo off
setlocal
REM Visible modern React/PySide6 launch for inspection. Isolated data only.
set "MSBOT_DATA_DIR=C:\Temp\VORQETIX_ISOLATED_VISIBLE\data_maps"
set "MSBOT_LEGACY_QT_UI=0"
set "MSBOT_RELEASE=0"
set "MSBOT_LAB=0"
set "QT_QPA_PLATFORM="
mkdir "%MSBOT_DATA_DIR%" >nul 2>nul
cd /d C:\GIT\VORQETIX-OWNER
C:\GIT\MapleStoryFarmingBot\.venv-ui\Scripts\python.exe -m msbot.modern_app
endlocal
