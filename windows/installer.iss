; TradeBot for Windows installer (Inno Setup 6). CI builds it with:
;   ISCC /DAppVersion=N /DSourceExe=path\TradeBot.exe /Ooutdir windows\installer.iss
; Installs for the current user only (no admin prompt), in English or Korean.
; Uninstall: Windows Settings -> Apps -> Installed apps -> TradeBot. That also deletes the app's
; settings and saved login on this PC. Nothing on the bot server is touched.

#ifndef AppVersion
  #define AppVersion "0"
#endif
#ifndef SourceExe
  #define SourceExe "bin\Release\net9.0-windows\win-x64\publish\TradeBot.exe"
#endif

[Setup]
AppId={{A3605ED6-E8C0-4EB8-9240-746F8ECEF7BA}
AppName=TradeBot
AppVersion=1.{#AppVersion}
AppVerName=TradeBot 1.{#AppVersion}
AppPublisher=TradeBot
VersionInfoVersion=1.{#AppVersion}.0.0
DefaultDirName={autopf}\TradeBot
DefaultGroupName=TradeBot
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputBaseFilename=TradeBot-Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\TradeBot.exe
UninstallDisplayName=TradeBot
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
RestartApplications=no
ShowLanguageDialog=yes
UsePreviousLanguage=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceExe}"; DestDir: "{app}"; DestName: "TradeBot.exe"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\TradeBot"; Filename: "{app}\TradeBot.exe"
Name: "{autodesktop}\TradeBot"; Filename: "{app}\TradeBot.exe"; Tasks: desktopicon

[Registry]
; The app starts in the language chosen here (it can be switched any time from its Language menu).
Root: HKCU; Subkey: "Software\TradeBot"; ValueType: string; ValueName: "InstallLang"; ValueData: "{language}"; Flags: uninsdeletekey

[Run]
Filename: "{app}\TradeBot.exe"; Description: "{cm:LaunchProgram,TradeBot}"; Flags: nowait postinstall skipifsilent
; After a self-update (silent install) open TradeBot again by itself.
Filename: "{app}\TradeBot.exe"; Flags: nowait; Check: WizardSilent

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\TradeBot"
Type: filesandordirs; Name: "{localappdata}\TradeBot"

[Code]
function InitializeUninstall(): Boolean;
var
  Code: Integer;
begin
  { close TradeBot if it's open, so its files can be removed }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im TradeBot.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(1000);
  Result := True;
end;
