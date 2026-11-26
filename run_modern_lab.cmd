@echo off
rem COSMIC LAB ONLY (local v83 test client, 800x600): the modern bot with the global monster library.
rem Own data folder data_lab (data_maps and the Classic set-ups are never touched); the character set-up is read
rem from data_test800. Maps are confirmed with the lab minimap titles (lab_titles\); a map without a lab title
rem is NOT confirmed and allows Dry run only (read-only, no input) with a warning.
cd /d "%~dp0"
set MSBOT_TEST_800X600=1
set MSBOT_LAB=1
".venv-ui\Scripts\python.exe" -m msbot.modern_app
