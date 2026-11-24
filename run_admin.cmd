@echo off
rem Starts the bot as administrator (needed when MapleStory itself runs as administrator).
powershell -NoProfile -Command "Start-Process -FilePath '%~dp0.venv\Scripts\python.exe' -ArgumentList '-m','msbot' -WorkingDirectory '%~dp0' -Verb RunAs"
