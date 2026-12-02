@echo off
rem Native normalisation component (rb8_norm2) - build and native checks. Developer machines only.
rem End users never build anything: the tested rb8_norm2.dll in this folder is shipped as it is.
rem
rem Run from this folder as:   .\build.cmd dll <output folder>     or     .\build.cmd asan <output folder>
rem Output goes to the folder you name, NEVER into this folder, so the tested binary cannot be overwritten by accident.
rem
rem Tested toolchain: Visual Studio 2022 17.14.37, MSVC toolset 14.44.35207 (cl 19.44.35228 x64),
rem                   Windows SDK 10.0.26100.0, target x64. The tested binary is identified in BINARY.json.
rem
rem Rules that keep the result bit-identical to OpenCV:
rem   - default floating point model (precise). Never /fp:fast.
rem   - no /arch option: the code stays baseline x64 (SSE2); AVX would also allow fused multiply-add.
rem   - default static C runtime (no /MD): the DLL then depends on KERNEL32.dll only.
rem A rebuild with this command and toolchain gives the same machine code as the tested binary but a different file
rem hash (time stamps). ANY new binary must pass "asan", the tests in tests/test_native_match.py and the offline
rem robustness checks before its hash replaces the one in BINARY.json and in msbot/perception/native_match.py.

if "%~2"=="" goto :usage
if not exist "%~2" mkdir "%~2"
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul 2>nul || goto :fail
set SRC=%~dp0
pushd "%~2"

if "%1"=="dll" goto :dll
if "%1"=="asan" goto :asan
popd
goto :usage

:dll
cl /nologo /O2 /W4 /LD "%SRC%rb8_norm2.c" /Fe:rb8_norm2.dll || goto :failpop
cl /nologo /W4 /analyze /c /Fo:analyze_tmp.obj "%SRC%rb8_norm2.c" || goto :failpop
certutil -hashfile rb8_norm2.dll SHA256
popd
goto :eof

:asan
rem AddressSanitizer, unoptimised and optimised; then one deliberate out-of-bounds read the sanitizer must stop.
cl /nologo /Od /Zi /W4 /fsanitize=address /I "%SRC%." "%SRC%test_native.c" /Fe:test_native_asan_od.exe /Fo:asan_od.obj /Fd:asan_od.pdb || goto :failpop
cl /nologo /O2 /Zi /W4 /fsanitize=address /I "%SRC%." "%SRC%test_native.c" /Fe:test_native_asan_o2.exe /Fo:asan_o2.obj /Fd:asan_o2.pdb || goto :failpop
.\test_native_asan_od.exe || goto :failpop
.\test_native_asan_o2.exe || goto :failpop
.\test_native_asan_o2.exe oob
popd
goto :eof

:usage
echo usage: .\build.cmd dll ^<output folder^>   ^|   .\build.cmd asan ^<output folder^>
exit /b 2

:failpop
popd
:fail
echo BUILD OR TEST FAILED
exit /b 1
