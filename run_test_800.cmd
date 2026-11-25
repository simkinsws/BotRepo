@echo off
rem TEST ONLY: the classic bot window, also accepting an 800x600 game window (e.g. a local test client).
rem Uses its own data folder (data_test800) - your real profiles in data\ and data_maps\ are not touched.
cd /d "%~dp0"
set MSBOT_TEST_800X600=1
set MSBOT_DATA_DIR=%~dp0data_test800
".venv\Scripts\python.exe" -m msbot
