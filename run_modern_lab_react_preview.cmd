@echo off
rem COSMIC LAB ONLY - PROOF OF CONCEPT: the modern bot (exactly as run_modern_lab.cmd) PLUS a separate READ-ONLY
rem React Dashboard preview window (Qt WebEngine). The preview only shows the bot's status: it has no buttons that
rem work and no way to send anything to the bot. Build it first in ..\msbot_react_proto with: npm run build:qt
cd /d "%~dp0"
set MSBOT_TEST_800X600=1
set MSBOT_LAB=1
set MSBOT_REACT_PREVIEW=%~dp0..\msbot_react_proto\dist-qt
".venv-ui\Scripts\python.exe" -m msbot.modern_app
