; Установщик SQ7 Theatre Player (Inno Setup). Собирается автоматически на GitHub.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{7E2B9C51-3F4A-4C8E-9B1D-5A6F0E2C8D41}
AppName=SQ7 Theatre Player
AppVersion={#AppVersion}
AppPublisher=SQ7 Theatre Player
DefaultDirName={autopf}\SQ7 Theatre Player
DefaultGroupName=SQ7 Theatre Player
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=Output
OutputBaseFilename=SQ7-Theatre-Player-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\SQ7 Theatre Player.exe
SetupIconFile=..\assets\icon.ico
CloseApplications=yes

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Ярлык на рабочем столе"; GroupDescription: "Дополнительно:"

[Files]
Source: "..\dist\SQ7 Theatre Player\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\SQ7 Theatre Player"; Filename: "{app}\SQ7 Theatre Player.exe"
Name: "{group}\Инструкция"; Filename: "{app}\README.md"
Name: "{group}\Удалить SQ7 Theatre Player"; Filename: "{uninstallexe}"
Name: "{autodesktop}\SQ7 Theatre Player"; Filename: "{app}\SQ7 Theatre Player.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\SQ7 Theatre Player.exe"; Description: "Запустить SQ7 Theatre Player"; Flags: nowait postinstall skipifsilent
