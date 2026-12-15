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
; Per user and writable: engines, models and transcripts live next to the app.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\CAPSHOW
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
MinVersion=10.0.17763
CloseApplications=force
OutputDir=..\dist
OutputBaseFilename=CAPSHOW-Setup-{#AppVersion}
SetupIconFile=..\logo\capshow.ico
WizardStyle=modern
Compression=lzma2

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\Portuguese.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[InstallDelete]
Type: filesandordirs; Name: "{app}\app"
Type: files; Name: "{app}\1-instalar.bat"
Type: files; Name: "{app}\2-testar.bat"
Type: files; Name: "{app}\3-recalcular.bat"

[Files]
Source: "..\dist\app\*"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\setup.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\app\*"; DestDir: "{app}\app"; Excludes: "__pycache__"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{autoprograms}\CAPSHOW"; Filename: "{app}\CAPSHOW.exe"
Name: "{autodesktop}\CAPSHOW"; Filename: "{app}\CAPSHOW.exe"

[Run]
Filename: "{app}\CAPSHOW.exe"; Description: "{cm:LaunchProgram,CAPSHOW}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\CAPSHOW.exe"; Flags: nowait; Check: Relaunch

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /t /im CAPSHOW.exe"; Flags: runhidden; RunOnceId: "stop"

[UninstallDelete]
; Everything that was downloaded goes. Transcripts and settings (dados) belong to the user and stay.
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\ferramentas"
Type: filesandordirs; Name: "{app}\modelos"
Type: filesandordirs; Name: "{app}\app"
Type: files; Name: "{app}\dados\*.log"
Type: files; Name: "{app}\dados\porta.txt"

[Code]
function Relaunch: Boolean;
begin
  { The app's own updater asks to be opened again }
  Result := ExpandConstant('{param:RELAUNCH|0}') = '1';
end;
