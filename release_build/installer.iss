; Inno Setup 6 script (F-01, R3): ONE setup EXE that installs everything. Customers install no Python, OpenCV, NumPy,
; compiler, runtime library or DLL by hand: the PyInstaller one-folder build carries them all.
; Compile ONLY through release_build/build.py, which passes the defines below, checks the bundle first and decides the
; distribution label (F-08). No code signing here: final build only (M9).
;
; Layout (msbot/install_layout.py, the contract R4's apply / rollback builds on):
;   {app} = {userpf}\MS Farm Bot = %LOCALAPPDATA%\Programs\MS Farm Bot   per-user, no administrator rights
;   {app}\MSFarmBot.exe                     the launcher (the shortcut's target)
;   {app}\current.json                      the active version record (format msbot-install/1)
;   {app}\versions\<AppVersion>\            the one-folder build: MSFarmBot.exe + _internal\
; User data (settings, profiles, calibration, logs, consented recordings) lives ONLY in %LOCALAPPDATA%\MS Farm Bot
; (msbot.release.data_root), outside {app}: this script never writes, replaces or removes anything there.

#ifndef AppVersion
  #error AppVersion is required (release_build/build.py passes /DAppVersion=<msbot.version.VERSION>)
#endif
#ifndef AppDir
  #error AppDir is required (the PyInstaller one-folder output)
#endif
#ifndef LauncherExe
  #error LauncherExe is required (the one-file launcher)
#endif
#ifndef OutputDir
  #error OutputDir is required
#endif
#ifdef Distributable
  #define Label ""
#else
  #define Label "-NOT-FOR-DISTRIBUTION"
#endif

#define AppName "MS Farm Bot"
#define AppExe "MSFarmBot.exe"
#define VersionsDir "versions"
#define StateFile "current.json"
#define StateFormat "msbot-install/1"

[Setup]
AppId={{6E1B7C2A-3F4D-4B8E-9A51-2C7D0E5F8B13}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}{#Label}
DefaultDirName={userpf}\{#AppName}
DisableDirPage=yes
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
AppMutex=Local\MSFarmBot.SingleInstance
SetupMutex=MSFarmBotSetup
CloseApplications=no
OutputDir={#OutputDir}
OutputBaseFilename=MSFarmBot-Setup-{#AppVersion}{#Label}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExe}
SetupLogging=yes

[InstallDelete]
; A full install is one clean version: earlier version folders and records under {app} only (program files, never
; user data). The application cannot be running: AppMutex stops setup while it is.
Type: filesandordirs; Name: "{app}\{#VersionsDir}"
Type: files; Name: "{app}\{#StateFile}"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}\{#VersionsDir}\{#AppVersion}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#LauncherExe}"; DestDir: "{app}"; DestName: "{#AppExe}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Everything under {app} that an update may have added (later version folders, the record). User data is kept.
Type: filesandordirs; Name: "{app}\{#VersionsDir}"
Type: files; Name: "{app}\{#StateFile}"
Type: dirifempty; Name: "{app}"

[Code]
function MoveFileExW(ExistingName, NewName: String; Flags: Cardinal): Boolean;
  external 'MoveFileExW@kernel32.dll stdcall';

const
  MOVEFILE_REPLACE_EXISTING = 1;
  MOVEFILE_WRITE_THROUGH = 8;

{ current.json for a fresh full install: this version, no previous, nothing pending. Written to a temporary file in
  the same folder, then moved over the record in one step (as msbot.install_layout.write_state does). }
procedure WriteState();
var
  Tmp, Dst, Json: String;
begin
  Dst := ExpandConstant('{app}\{#StateFile}');
  Tmp := Dst + '.setup.tmp';
  Json := '{"format": "{#StateFormat}", "current": "{#AppVersion}", "previous": null, "pending": null}' + #10;
  if not SaveStringToFile(Tmp, Json, False) then
    RaiseException('could not write ' + Tmp);
  if not MoveFileExW(Tmp, Dst, MOVEFILE_REPLACE_EXISTING or MOVEFILE_WRITE_THROUGH) then
  begin
    DeleteFile(Tmp);
    RaiseException('could not replace ' + Dst);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    WriteState();
end;
