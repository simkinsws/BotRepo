@echo off
rem Map-library version as administrator (needed when MapleStory itself runs as administrator).
powershell -NoProfile -Command "Start-Process -FilePath '%~dp0.venv\Scripts\python.exe' -ArgumentList '-m','msbot.maps_app' -WorkingDirectory '%~dp0' -Verb RunAs"
