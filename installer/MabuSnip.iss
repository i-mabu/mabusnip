; ------------------
; MabuSnip インストーラー（Inno Setup）
; ------------------

#define MyAppName "MabuSnip"
#define MyAppVersion "0.4.2"
#define MyAppPublisher "i-mabu"
#define MyAppExeName "MabuSnip.exe"

[Setup]
AppId={{8F3A2B6E-4C1D-4E7A-9B2F-1A2B3C4D5E6F}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=MabuSnip-Setup-{#MyAppVersion}
SetupIconFile=..\assets\mabusnip.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"

[Tasks]
Name: "desktopicon"; Description: "デスクトップにアイコンを作成する"; GroupDescription: "追加タスク:"
Name: "startup"; Description: "Windowsログイン時にバックグラウンドで起動する"; GroupDescription: "追加タスク:"

[Files]
Source: "..\dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{userstartup}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--background"; Tasks: startup

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--background"; Description: "MabuSnipをバックグラウンドで起動する"; Flags: nowait postinstall skipifsilent
