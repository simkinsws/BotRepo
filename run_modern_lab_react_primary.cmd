@echo off
rem COSMIC LAB ONLY - R1: the React window is the MAIN window (read-only bot controls; Start / Stop / emergency
rem stop and every gameplay control stay in the Qt window: 'Open in main window'). The Qt window is the hidden
rem fallback. Build first in ..\msbot_react_proto with: npm run build:qt
cd /d "%~dp0"
set MSBOT_TEST_800X600=1
set MSBOT_LAB=1
set MSBOT_REACT_PREVIEW=%~dp0..\msbot_react_proto\dist-qt
set MSBOT_REACT_PRIMARY=1
".venv-ui\Scripts\python.exe" -m msbot.modern_app
