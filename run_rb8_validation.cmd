@echo off
rem R-B8 VALIDATION (Cosmic lab, read-only): same as run_modern_lab_react_primary.cmd plus R-B8 evidence frames
rem (1 picture every 2 s while R-B8 diagnostics are on) in data_lab\rb8_sessions\DATE-TIME\evidence.
set MSBOT_RB8_EVIDENCE=1
call "%~dp0run_modern_lab_react_primary.cmd"
