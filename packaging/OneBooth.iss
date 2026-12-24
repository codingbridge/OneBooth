; Inno Setup script for OneBooth. Build with packaging\build.ps1, which runs
; PyInstaller first and passes the version in with /DAppVersion=...

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6F1C2A4E-8B7D-4F0A-9C55-0B0E1A7D3C21}
AppName=OneBooth
AppVersion={#AppVersion}
AppPublisher=OneBooth
; C:\Apps\OneBooth, so the default lyrics folder (..\lyrics) is C:\Apps\lyrics,
; next to the PPT download folder C:\Apps\WeeklyPPT.
DefaultDirName=C:\Apps\OneBooth
DisableProgramGroupPage=yes
DefaultGroupName=OneBooth
; Admin rights are needed for the firewall rule that lets iPads and phones connect.
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=OneBooth-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\OneBooth.exe
UninstallDisplayName=OneBooth
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "autostart"; Description: "Start OneBooth when Windows starts"; GroupDescription: "Startup:"; Flags: unchecked

[Dirs]
; OneBooth writes config.json and the Google sign-in token next to the .exe,
; so every user on the laptop needs write access to the install folder.
Name: "{app}"; Permissions: users-modify

[Files]
Source: "..\dist\OneBooth\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\OneBooth"; Filename: "{app}\OneBooth.exe"; WorkingDir: "{app}"
Name: "{group}\OneBooth console (browser)"; Filename: "http://localhost:5050/"
Name: "{group}\Uninstall OneBooth"; Filename: "{uninstallexe}"
Name: "{autodesktop}\OneBooth"; Filename: "{app}\OneBooth.exe"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{commonstartup}\OneBooth"; Filename: "{app}\OneBooth.exe"; WorkingDir: "{app}"; Flags: runminimized; Tasks: autostart

[Run]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""OneBooth"""; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""OneBooth"" dir=in action=allow program=""{app}\OneBooth.exe"" enable=yes profile=any"; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."
Filename: "{app}\OneBooth.exe"; WorkingDir: "{app}"; Description: "Start OneBooth now"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM OneBooth.exe"; Flags: runhidden; RunOnceId: "StopOneBooth"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""OneBooth"""; Flags: runhidden; RunOnceId: "DelFirewallRule"

; config.json, credentials.json and token_*.pickle are created after install,
; so the uninstaller leaves them in place (keeps the PIN and Google sign-in).
