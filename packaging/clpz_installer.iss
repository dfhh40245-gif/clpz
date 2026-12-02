; CLPZ Windows installer — Inno Setup 6
; Build: "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\clpz_installer.iss
; Produces: packaging\out\CLPZ-Setup-Windows-x64.exe

#define AppName "CLPZ"
#define AppVersion "1.0.15"
#define AppPublisher "CLPZ"
#define AppExe "CLPZ.exe"

[Setup]
AppId={{7C1B3812-9A4E-4E7D-8B31-CLPZDESKTOP1}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\CLPZ
DefaultGroupName=CLPZ
DisableProgramGroupPage=yes
OutputDir=out
OutputBaseFilename=CLPZ-Setup-Windows-x64
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\{#AppExe}
; user data (data\ = accounts/credits/jobs) is preserved on uninstall
UninstallFilesDir={app}\unins

[Files]
; everything from the assembled package except user data dirs
Source: "out\CLPZ\CLPZ.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "out\CLPZ\clpz_server\*"; DestDir: "{app}\clpz_server"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "out\CLPZ\bin\*"; DestDir: "{app}\bin"; Flags: ignoreversion
Source: "out\CLPZ\frontend\*"; DestDir: "{app}\frontend"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "out\CLPZ\frontend-app-dist\*"; DestDir: "{app}\frontend-app-dist"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "out\CLPZ\models\*"; DestDir: "{app}\models"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\CLPZ"; Filename: "{app}\{#AppExe}"
Name: "{group}\Uninstall CLPZ"; Filename: "{uninstallexe}"
Name: "{autodesktop}\CLPZ"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; clpz:// custom protocol (per-user: works with /CURRENTUSER, no admin).
; The website's post-login handoff fires clpz://signin to bring the running
; app forward; the launcher focuses the existing window and exits. No
; tokens or credentials ever travel in the URL — desktop auth completes
; through the polling handoff. uninsdeletekey removes all of it on uninstall.
Root: HKCU; Subkey: "Software\Classes\clpz"; ValueType: string; ValueName: ""; ValueData: "URL:CLPZ Protocol"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\clpz"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\clpz\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExe},0"
Root: HKCU; Subkey: "Software\Classes\clpz\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; nothing: data\ (accounts, credits, jobs, clips) intentionally preserved
