; Instalador do PartituraLab (Inno Setup 6).
; Empacota a pasta gerada pelo PyInstaller (dist\PartituraLab) num único Setup.exe.
; Uso: iscc /DAppVersion=0.1.0 installer\partituralab.iss
; Instala por usuário (sem pedir administrador); quem rodar como administrador
; pode escolher instalar para todos.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6E0F3C8A-5B1D-4C55-9C7E-2F6B8D1A4E90}
AppName=PartituraLab
AppVersion={#AppVersion}
AppPublisher=PartituraLab
AppPublisherURL=https://github.com/ericvalter/PartituraLab
DefaultDirName={autopf}\PartituraLab
DefaultGroupName=PartituraLab
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=PartituraLab-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\PartituraLab.exe

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\PartituraLab\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\PartituraLab"; Filename: "{app}\PartituraLab.exe"
Name: "{group}\{cm:UninstallProgram,PartituraLab}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\PartituraLab"; Filename: "{app}\PartituraLab.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PartituraLab.exe"; Description: "{cm:LaunchProgram,PartituraLab}"; Flags: nowait postinstall skipifsilent
