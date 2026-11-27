; Installer di SirJoe Foto (Inno Setup 6)
#define AppVer GetEnv("APP_VERSION")
#if AppVer == ""
  #define AppVer "1.0.0"
#endif

[Setup]
AppId={{7C1B4E52-5F0A-4C61-9E0B-51A0F0F05A11}
AppName=SirJoe Foto
AppVersion={#AppVer}
AppPublisher=SirJoe
DefaultDirName={localappdata}\Programs\SirJoe Foto
DefaultGroupName=SirJoe Foto
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=SirJoeFoto-Setup-{#AppVer}
SetupIconFile=..\sirjoefoto\assets\sirjoefoto.ico
UninstallDisplayIcon={app}\SirJoeFoto.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible

[Languages]
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"

[Tasks]
Name: "desktopicon"; Description: "Crea un'icona sul desktop"; GroupDescription: "Icone aggiuntive:"

[Files]
Source: "..\dist\SirJoeFoto\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\SirJoe Foto"; Filename: "{app}\SirJoeFoto.exe"
Name: "{group}\Disinstalla SirJoe Foto"; Filename: "{uninstallexe}"
Name: "{autodesktop}\SirJoe Foto"; Filename: "{app}\SirJoeFoto.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\SirJoeFoto.exe"; Description: "Avvia SirJoe Foto"; Flags: nowait postinstall skipifsilent
