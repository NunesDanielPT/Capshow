; Built by .github/workflows/release.yml with /DAppVersion=x.y.z
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
[Setup]
AppId={{D9252315-8FE1-46D9-9A0C-D79C6E751A91}
AppName=CAPSHOW
AppVersion={#AppVersion}
AppPublisher=Daniel Nunes
AppPublisherURL=https://github.com/NunesDanielPT/Capshow
UninstallDisplayName=CAPSHOW
UninstallDisplayIcon={app}\CAPSHOW.exe
; Per user and writable: engines, models and results live next to the app.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\CAPSHOW
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=CAPSHOW-Setup-{#AppVersion}
SetupIconFile=..\logo\capshow.ico
WizardStyle=modern
Compression=lzma2

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\Portuguese.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\dist\CAPSHOW.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\engine-bench\*.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\engine-bench\app\*"; DestDir: "{app}\app"; Excludes: "__pycache__"; Flags: ignoreversion

[Dirs]
Name: "{app}\audio\pt"
Name: "{app}\audio\en"

[Icons]
Name: "{autoprograms}\CAPSHOW"; Filename: "{app}\CAPSHOW.exe"
Name: "{autodesktop}\CAPSHOW"; Filename: "{app}\CAPSHOW.exe"

[Run]
Filename: "{app}\CAPSHOW.exe"; Description: "{cm:LaunchProgram,CAPSHOW}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Audio and results belong to the user and stay.
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\ferramentas"
Type: filesandordirs; Name: "{app}\modelos"
Type: filesandordirs; Name: "{app}\app"
