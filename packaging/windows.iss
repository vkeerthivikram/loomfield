[Setup]
AppId=LoomfieldStudio
AppName=Loomfield Studio
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Loomfield
DefaultGroupName=Loomfield
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename=Loomfield-{#AppVersion}-Windows
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\Loomfield.exe
[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
[Icons]
Name: "{group}\Loomfield Studio"; Filename: "{app}\Loomfield.exe"
[Run]
Filename: "{app}\Loomfield.exe"; Description: "Open Loomfield Studio"; Flags: nowait postinstall skipifsilent
