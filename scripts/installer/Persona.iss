[Setup]
AppId={{E407DBA6-641C-4D30-BF87-6B18428B40FB}
AppName=Persona
AppVersion={#PersonaVersion}
DefaultDirName={userpf}\Persona
DefaultGroupName=Persona
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=Persona-Setup-Windows-x64
SolidCompression=yes

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "send_to.py"; DestDir: "{app}\app"; Flags: ignoreversion

[Icons]
Name: "{group}\Persona"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B ""{app}\app\launch.pyw"""
Name: "{usersendto}\Persona per AI"; Filename: "{app}\runtime\python.exe"; Parameters: "-B ""{app}\app\send_to.py"""; WorkingDir: "{app}"
