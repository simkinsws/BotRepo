@echo off
rem PROTOTYPE of the redesigned UI (branch ui-redesign-prototype, test environment .venv-ui). run_maps.cmd / run.cmd stay as they were.
cd /d "%~dp0"
".venv-ui\Scripts\python.exe" -m msbot.modern_app
