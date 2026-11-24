@echo off
rem Map-library version: choose your map first. Uses its own data folder (data_maps); run.cmd stays as it was.
cd /d "%~dp0"
".venv\Scripts\python.exe" -m msbot.maps_app
