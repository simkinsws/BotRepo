; Inno Setup 6 script (F-01, R3): ONE setup EXE that installs everything. Customers install no Python, OpenCV, NumPy,
; compiler, runtime library or DLL by hand: the PyInstaller one-folder build carries them all.
; Compile ONLY through release_build/build.py, which passes the defines below, checks the bundle first and decides the
; distribution label (F-08). No code signing here: final build only (M9).
;
; Layout (msbot/install_layout.py, the contract R4's apply / rollback builds on):
;   {app} = {userpf}\MS Farm Bot = %LOCALAPPDATA%\Programs\MS Farm Bot   per-user, no administrator rights (default)
;           or a folder the user chooses on the folder page of a FIRST install (user, 2026-12-07), protected in [Code]:
;           new or empty, or an existing MS Farm Bot installation; never overlapping the user-data folder; never inside
;           a source checkout. A reinstall or update keeps the folder of the installation it finds (DisableDirPage=auto).
;           The launcher and the updater work from the launcher's own folder (release_build/launcher.py).
;   {app}\MSFarmBot.exe                     the launcher (the shortcut's target)
;   {app}\current.json                      the active version record (format msbot-install/1)
;   {app}\versions\<AppVersion>\            the one-folder build: MSFarmBot.exe + _internal\
; User data (settings, profiles, calibration, logs, consented recordings) lives ONLY in %LOCALAPPDATA%\MS Farm Bot
; (msbot.release.data_root), outside {app}: this script never writes, replaces or removes anything there.
;
; Licences (V1_LICENSING_STATUS.md, 2026-12-07; release_build/licenses.py, decisions.py):
;   - the end-user terms page (LicenseFile): release_build/notices/END_USER_TERMS.txt (approved by the owner for release
;     preparation, 2026-12-10). A distributable installer refuses a DRAFT first line here and in licenses.py;
;   - a third-party summary page before installing (InfoBeforeFile): notices/THIRD_PARTY_SUMMARY.txt;
;   - the licence texts and notices (release_build/notices: LGPL-3.0, GPL-3.0, LGPL-2.1, the Qt replacement
;     instructions, the source offer, Qt's and Chromium's notices) installed into {app}\versions\<version>\licenses,
;     beside THIRD_PARTY_NOTICES.txt (written into the app folder by build.py).
;   - Per user, writable by the user (PrivilegesRequired=lowest, no ACL change): the Qt files stay replaceable (LGPL).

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

; AppName is an IDENTIFIER: the default install folder {userpf}\<AppName> (msbot.release.APP_DIR_NAME,
; msbot.install_layout.install_root). Never derive an identifier from AppDisplayName.
; AppDisplayName is DISPLAY ONLY (owner, 2026-12-14; msbot.branding.PRODUCT_NAME): the wizard's window titles and
; texts, the Add/Remove Programs name, the folder-page messages and the Start-menu / desktop shortcut names (owner,
; 2026-12-14: no existing installation is migrated - there are no installs other than the owner's; a full install over
; an older one leaves its "MS Farm Bot" shortcut, which still works). AppId below stays the same, so upgrades, Auto Update
; and the uninstall entry are unchanged.
#define AppName "MS Farm Bot"
#define AppDisplayName "VORQETIX"
#define AppExe "MSFarmBot.exe"
#define VersionsDir "versions"
#define StateFile "current.json"
#define StateFormat "msbot-install/1"
#define NoticesDir "notices"
#define LicencesDir "licenses"
#define TermsFile "notices\END_USER_TERMS.txt"
#define SummaryFile "notices\THIRD_PARTY_SUMMARY.txt"
#define DraftMarker "DRAFT - NOT FOR DISTRIBUTION"

#ifdef Distributable
  #define TermsHandle FileOpen(AddBackslash(SourcePath) + TermsFile)
  #if TermsHandle == 0
    #error The end-user terms file is missing: a distributable installer needs the user's terms (END_USER_TERMS_DECISION)
  #endif
  #define TermsFirstLine FileRead(TermsHandle)
  #expr FileClose(TermsHandle)
  #if Pos(DraftMarker, TermsFirstLine) > 0
    #error The end-user terms are still the DRAFT placeholder: a distributable installer needs the user's terms
  #endif
#endif

[Setup]
AppId={{6E1B7C2A-3F4D-4B8E-9A51-2C7D0E5F8B13}
AppName={#AppDisplayName}
AppVersion={#AppVersion}
AppVerName={#AppDisplayName} {#AppVersion}{#Label}
DefaultDirName={userpf}\{#AppName}
DisableDirPage=auto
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
UninstallDisplayName={#AppDisplayName}
UninstallDisplayIcon={app}\{#AppExe}
SetupLogging=no
LicenseFile={#TermsFile}
InfoBeforeFile={#SummaryFile}

[InstallDelete]
; A full install is one clean version: earlier version folders and records under {app} only (program files, never
; user data). The application cannot be running: AppMutex stops setup while it is.
Type: filesandordirs; Name: "{app}\{#VersionsDir}"
Type: files; Name: "{app}\{#StateFile}"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}\{#VersionsDir}\{#AppVersion}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#LauncherExe}"; DestDir: "{app}"; DestName: "{#AppExe}"; Flags: ignoreversion
Source: "{#NoticesDir}\*"; DestDir: "{app}\{#VersionsDir}\{#AppVersion}\{#LicencesDir}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Tasks]
; One optional Desktop shortcut to the same launcher (offered, ticked by default; removed by the uninstaller)
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Icons]
Name: "{autoprograms}\{#AppDisplayName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppDisplayName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start {#AppDisplayName}"; Flags: nowait postinstall skipifsilent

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

(* The folder page (user, 2026-12-07): the default stays {userpf}\MS Farm Bot, and a first install may choose another
  folder. [InstallDelete] / [UninstallDelete] remove {app}\versions and {app}\current.json, so a chosen folder must be
  new or empty, or an existing MS Farm Bot installation; it may never overlap the per-user data folder or sit inside a
  source checkout of this project. Checked when Next is pressed on the folder page and again right before installing
  (PrepareToInstall: also silent installs, /DIR and a folder taken from an earlier installation). Read-only checks:
  nothing here writes, moves or deletes. The folder Setup recorded for this AppId stays repairable even when an
  interrupted reinstall or a quarantined launcher left it incomplete. Known limit: paths are compared as text (case
  folded), so an 8.3 short name or a junction is not resolved here; the launcher and the updater still refuse an
  overlapping layout at run time (msbot.install_layout.separate, resolved paths). A FIRST install killed mid-copy
  (nothing recorded yet) leaves a folder that is refused: choose another folder or clear it. *)
const
  DataDirName = 'MS Farm Bot';         { msbot.release.APP_DIR_NAME: the per-user data folder %LOCALAPPDATA%\<this> }
  CheckoutMarker = 'msbot\release.py';  { a folder holding this file is a source checkout of this project }

function NormDir(Dir: String): String;
begin
  Result := AddBackslash(AnsiLowercase(ExpandFileName(Trim(Dir))));
end;

{ The same rule as msbot.release.user_folder: %LOCALAPPDATA%, else <home>\AppData\Local. Only compared, never used. }
function DataDir(): String;
var
  Base: String;
begin
  Base := GetEnv('LOCALAPPDATA');
  if Base = '' then
    Base := AddBackslash(GetEnv('USERPROFILE')) + 'AppData\Local';
  Result := AddBackslash(Base) + DataDirName;
end;

{ Fail closed: a folder that cannot be listed counts as not empty. }
function DirIsEmpty(Dir: String): Boolean;
var
  F: TFindRec;
  Found: Boolean;
begin
  Result := False;
  if not FindFirst(AddBackslash(Dir) + '*', F) then
    Exit;
  try
    Found := False;
    repeat
      if (F.Name <> '.') and (F.Name <> '..') then
      begin
        Found := True;
        Break;
      end;
    until not FindNext(F);
    Result := not Found;
  finally
    FindClose(F);
  end;
end;

{ A complete installation, or the folder Setup recorded for this AppId that still holds one of our own files (an
  interrupted reinstall or a quarantined launcher must stay repairable). }
function IsInstallation(Dir: String): Boolean;
var
  D: String;
begin
  D := AddBackslash(Dir);
  Result := FileExists(D + '{#AppExe}') and DirExists(D + '{#VersionsDir}');
  if (not Result) and (WizardForm.PrevAppDir <> '') and (NormDir(Dir) = NormDir(WizardForm.PrevAppDir)) then
    Result := FileExists(D + '{#AppExe}') or DirExists(D + '{#VersionsDir}') or FileExists(D + '{#StateFile}') or
              FileExists(D + 'unins000.dat');
end;

{ The folder itself or any folder above it holds the checkout marker. }
function InCheckout(Dir: String): Boolean;
var
  D, Up: String;
  I: Integer;
begin
  Result := False;
  D := RemoveBackslashUnlessRoot(ExpandFileName(Trim(Dir)));
  for I := 1 to 64 do
  begin
    if FileExists(AddBackslash(D) + CheckoutMarker) then
    begin
      Result := True;
      Exit;
    end;
    Up := ExtractFileDir(D);
    if (Up = '') or (Up = D) then
      Exit;
    D := Up;
  end;
end;

{ '' when the folder may receive the installation, else why not (shown to the user). }
function DirProblem(Dir: String): String;
var
  A, B: String;
begin
  Result := '';
  A := NormDir(Dir);
  B := NormDir(DataDir());
  if (Pos(B, A) = 1) or (Pos(A, B) = 1) then
    Result := 'This folder overlaps the folder that keeps your settings and calibration (' + DataDir() +
              '). Choose another folder.'
  else if InCheckout(Dir) then
    Result := 'This folder is inside a source code folder of {#AppDisplayName}. Choose another folder.'
  else if DirExists(Dir) and (not DirIsEmpty(Dir)) and (not IsInstallation(Dir)) then
    Result := 'This folder already contains other files. Choose a new or empty folder, or the folder of an ' +
              'existing {#AppDisplayName} installation.';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Problem: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    Problem := DirProblem(WizardDirValue);
    if Problem <> '' then
    begin
      SuppressibleMsgBox(Problem, mbError, MB_OK, IDOK);
      Result := False;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := DirProblem(ExpandConstant('{app}'));
end;
