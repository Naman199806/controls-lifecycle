; Inno Setup 6 script for the Controls Lifecycle on-prem collector.
; Build (from services/collector, after `pyinstaller packaging/collector.spec`):
;   iscc /DAppVersion=0.1.0 packaging\installer.iss     -> dist\ControlsLifecycleCollector-Setup-0.1.0.exe
;
; What it does
;   - copies collector.exe to   C:\Program Files\ControlsLifecycle\Collector
;   - config, encrypted key and queue live in C:\ProgramData\ControlsLifecycle\Collector (never in [Files])
;   - registers the Windows service ControlsLifecycleCollector (auto start at boot) via `collector service install`
;   - on a fresh install, opens `collector configure` (API URL, API key stored with DPAPI, folders), runs doctor,
;     then starts the service; on an update, stops the service before copying and restarts it after
;   - uninstall removes the service and binaries; config is kept unless the admin says Yes (default No)
;     or passes /PURGE to a silent uninstall
; Silent install: Setup.exe /VERYSILENT /SUPPRESSMSGBOXES, then run `collector configure` and
;   `collector service start` (see docs/runbooks/collector-install.md).

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#define AppName "Controls Lifecycle Collector"
#define ServiceName "ControlsLifecycleCollector"
#define DataDir "{commonappdata}\ControlsLifecycle\Collector"

[Setup]
AppId={{6F1C2C8E-5B7A-4E2B-9B7E-3C1D7A0C5E59}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Controls Lifecycle
DefaultDirName={autopf}\ControlsLifecycle\Collector
DisableDirPage=auto
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=ControlsLifecycleCollector-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\collector.exe
UninstallDisplayName={#AppName}
CloseApplications=no
SetupLogging=yes

[Files]
Source: "..\dist\collector.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "collector.example.toml"; DestDir: "{app}"; Flags: ignoreversion
Source: "release-key.pub"; DestDir: "{app}"; Flags: ignoreversion

[Run]
; Register (or re-point, on update) the service and lock the data dir to SYSTEM, Administrators and the service.
Filename: "{app}\collector.exe"; Parameters: "service install"; Flags: runhidden waituntilterminated; StatusMsg: "Registering the Windows service..."
; Update: config already exists, so start straight away. Fresh install: no-op until configured.
Filename: "{app}\collector.exe"; Parameters: "service start --if-configured"; Flags: runhidden waituntilterminated; StatusMsg: "Starting the collector..."
; Fresh install: first-run setup in a console window (the API key prompt is hidden), doctor, then start.
Filename: "{app}\collector.exe"; Parameters: "configure --if-missing --start"; Description: "Configure the collector now (API URL, API key, folders to watch)"; Flags: postinstall waituntilterminated skipifsilent; Check: ConfigMissing

[UninstallRun]
Filename: "{app}\collector.exe"; Parameters: "service remove"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveService"

[Code]
function ConfigMissing: Boolean;
begin
  Result := not FileExists(ExpandConstant('{#DataDir}\collector.toml'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  { Update: stop the running service so collector.exe can be replaced. net stop waits for it. }
  Exec(ExpandConstant('{sys}\net.exe'), 'stop {#ServiceName}', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;

function PurgeRequested: Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/PURGE') = 0 then
      Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Purge: Boolean;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    Purge := PurgeRequested;
    if (not Purge) and (not UninstallSilent) then
      Purge := MsgBox('Also delete the collector configuration, the encrypted API key and the upload queue in'
        + #13#10 + ExpandConstant('{#DataDir}') + '?' + #13#10#13#10
        + 'Choose No to keep them for a later reinstall.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
    if Purge then
      DelTree(ExpandConstant('{#DataDir}'), True, True, True);
  end;
end;
