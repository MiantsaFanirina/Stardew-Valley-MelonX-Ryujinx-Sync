; SwitchSync installer. build.ps1 passes the payload and architecture:
;   x64   -> dist\x64\SwitchSync.exe
;   x86   -> dist\x86\SwitchSync.exe
;   ARM64 -> dist\x64\SwitchSync.exe (runs under Windows 11 x64 emulation)

#ifndef MyPayload
  #define MyPayload "..\dist\x64\SwitchSync.exe"
#endif
#ifndef OutputName
  #define OutputName "SwitchSync-Setup-x64"
#endif
#ifndef ArchAllowed
  #define ArchAllowed "x64compatible"
#endif
#ifndef ArchInstallMode
  #define ArchInstallMode "x64compatible"
#endif
#ifndef AppVersion
  #define AppVersion "1.1.0"
#endif

[Setup]
AppId={{7B41E8D7-6E14-4B7E-9A17-7A60F6C2C8D1}
AppName=SwitchSync
AppVersion={#AppVersion}
AppVerName=SwitchSync {#AppVersion}
AppPublisher=SwitchSync
AppPublisherURL=https://github.com/MiantsaFanirina/SwitchSync
AppSupportURL=https://github.com/MiantsaFanirina/SwitchSync/issues
AppUpdatesURL=https://github.com/MiantsaFanirina/SwitchSync/releases
DefaultDirName={localappdata}\Programs\SwitchSync
DefaultGroupName=SwitchSync
DisableProgramGroupPage=yes
OutputDir=output
OutputBaseFilename={#OutputName}
SetupIconFile=..\assets\switchsync.ico
UninstallDisplayIcon={app}\SwitchSync.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
; SwitchSync reads and writes save folders, so the app itself carries an
; administrator manifest. The installer must run elevated too: a non elevated
; Setup cannot start an administrator exe, which failed with CreateProcess
; error 740 when it tried to close the watcher and open the app at the end.
PrivilegesRequired=admin
UsedUserAreasWarning=no
CloseApplications=yes
RestartApplications=no
ArchitecturesAllowed={#ArchAllowed}
ArchitecturesInstallIn64BitMode={#ArchInstallMode}
AppMutex=Local\SwitchSyncGuiMutex
ShowLanguageDialog=no
DisableWelcomePage=no
MinVersion=10.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked
Name: "startup"; Description: "Start SwitchSync when I sign in to Windows"; GroupDescription: "Startup:"; Flags: checkedonce

[Dirs]
Name: "{app}\logs"
Name: "{app}\state"
Name: "{app}\backups"

[Files]
Source: {#MyPayload}; DestDir: "{app}"; DestName: "SwitchSync.exe"; Flags: ignoreversion
Source: "..\config.json"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\HOW_TO_RUN_AND_STOP.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\install_startup.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\uninstall_startup.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\assets\switchsync.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\assets\fonts\LICENSE-lucide.txt"; DestDir: "{app}\licenses"; Flags: ignoreversion

[Icons]
Name: "{group}\SwitchSync"; Filename: "{app}\SwitchSync.exe"; IconFilename: "{app}\switchsync.ico"
Name: "{group}\SwitchSync log"; Filename: "{app}\logs"; IconFilename: "{app}\switchsync.ico"
Name: "{group}\Uninstall SwitchSync"; Filename: "{uninstallexe}"
Name: "{autodesktop}\SwitchSync"; Filename: "{app}\SwitchSync.exe"; IconFilename: "{app}\switchsync.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\SwitchSync.exe"; Parameters: "install-startup"; Tasks: startup; Flags: runhidden waituntilterminated; StatusMsg: "Registering the SwitchSync sign-in task..."
Filename: "{app}\SwitchSync.exe"; Description: "Open SwitchSync"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\SwitchSync.exe"; Parameters: "stop"; Flags: runhidden waituntilterminated; RunOnceId: "StopSwitchSync"
Filename: "{app}\SwitchSync.exe"; Parameters: "uninstall-startup"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveSwitchSyncTask"

[Code]
procedure StopWatcherBeforeInstall();
var
  ResultCode: Integer;
  StopFile: String;
begin
  if FileExists(ExpandConstant('{app}\SwitchSync.exe')) then
  begin
    Exec(
      ExpandConstant('{app}\SwitchSync.exe'),
      'stop',
      ExpandConstant('{app}'),
      SW_HIDE,
      ewWaitUntilTerminated,
      ResultCode
    );
  end;
  { Covers a version that did not understand the stop command yet. }
  if DirExists(ExpandConstant('{app}\state')) then
  begin
    StopFile := ExpandConstant('{app}\state\stop.request');
    SaveStringToFile(StopFile, 'stop', False);
    Sleep(1200);
  end;
end;

procedure RemovePreviousPerUserInstall();
var
  OldKey, OldGroup: String;
begin
  { Inno can upgrade a per user install to a per machine one, but it keeps the
    old Add/Remove entry and its Start menu folder so each can be removed on
    its own. They now point at the same uninstaller and the same exe, so the
    stale copy would leave a second SwitchSync in Apps and a dead entry once
    either one is uninstalled. Keep only the per machine entry. }
  OldKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\' +
    '{7B41E8D7-6E14-4B7E-9A17-7A60F6C2C8D1}_is1';
  if RegKeyExists(HKEY_LOCAL_MACHINE, OldKey) and
     RegKeyExists(HKEY_CURRENT_USER, OldKey) then
  begin
    RegDeleteKeyIncludingSubkeys(HKEY_CURRENT_USER, OldKey);
    RegWriteStringValue(
      HKEY_LOCAL_MACHINE, OldKey, 'DisplayName', 'SwitchSync {#AppVersion}'
    );
  end;

  OldGroup := ExpandConstant('{userprograms}\SwitchSync');
  if (OldGroup <> ExpandConstant('{commonprograms}\SwitchSync')) and
     DirExists(OldGroup) then
    DelTree(OldGroup, True, True, True);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    StopWatcherBeforeInstall()
  else if CurStep = ssPostInstall then
    RemovePreviousPerUserInstall();
end;
