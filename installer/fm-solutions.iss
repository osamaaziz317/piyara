#ifndef Payload
  #define Payload "..\build\windows\payload"
#endif
#ifndef BuildVersion
  #define BuildVersion "1.0.0"
#endif

[Setup]
#ifdef DatabaseRepair
AppId={{22A88E6D-0C4B-4F56-AA82-CE48F28FB656}
AppName=FM Solutions Database Repair
CreateAppDir=no
Uninstallable=no
OutputBaseFilename=FM Solutions Database Repair
#else
AppId={{DC7C9B64-90C3-4F5C-A167-B02FB8944C84}
AppName=FM Solutions
DefaultDirName={autopf}\FM Solutions
DisableDirPage=yes
UsePreviousAppDir=no
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\app\FM Solutions.exe
SetupIconFile={#Payload}\app\_internal\web\assets\fm.ico
OutputBaseFilename=FM Solutions Setup
#endif
AppVersion={#BuildVersion}
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.22000
SetupMutex=Global\FM Solutions Installation
OutputDir=..\dist\windows
Compression=lzma2/fast
SolidCompression=yes
SetupLogging=yes
WizardStyle=modern

[Files]
Source: "{#Payload}\maintenance\*"; DestDir: "{tmp}\fm-maintenance"; Flags: dontcopy recursesubdirs createallsubdirs
#ifdef DatabaseRepair
Source: "{#Payload}\postgres\bin\FM Solutions PostgreSQL Service.exe"; DestDir: "{code:AppDirectory}\postgres\bin"; Flags: ignoreversion
#else
Source: "{#Payload}\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Payload}\maintenance\*"; DestDir: "{app}\maintenance"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Payload}\postgres\*"; DestDir: "{app}\postgres"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Payload}\browser\*"; DestDir: "{app}\browser"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif
Source: "{#Payload}\seed\shop-starting-data.dump"; DestDir: "{tmp}\fm-seed"; Flags: deleteafterinstall
Source: "{#Payload}\seed\seed-manifest.json"; DestDir: "{tmp}\fm-seed"; Flags: deleteafterinstall
Source: "{#Payload}\vc_redist.x64.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall

#ifndef DatabaseRepair
[Icons]
Name: "{autoprograms}\FM Solutions"; Filename: "{app}\app\FM Solutions.exe"; IconFilename: "{app}\app\_internal\web\assets\fm.ico"
Name: "{autodesktop}\FM Solutions"; Filename: "{app}\app\FM Solutions.exe"; IconFilename: "{app}\app\_internal\web\assets\fm.ico"
#endif

[Run]
Filename: "{code:AppDirectory}\app\FM Solutions.exe"; Description: "Open FM Solutions"; Flags: postinstall nowait runasoriginaluser skipifsilent; Check: CanOpenApp

[Code]
var
  DatabaseReady: Boolean;
  DatabaseError: String;
  MaintenanceLock: THandle;
#ifndef DatabaseRepair
  BooksPage: TInputOptionWizardPage;

procedure InitializeWizard();
begin
  if WizardSilent or not FileExists(ExpandConstant('{commonappdata}\FM Solutions\installation.json')) then
    exit;
  BooksPage := CreateInputOptionPage(wpWelcome, 'Choose the business for this PC',
    'FM Solutions found an existing installation.',
    'A new client starts with empty books and requires activation and a new owner password. ' +
    'Setup saves a recovery copy of the previous business on this PC.',
    True, False);
  BooksPage.Add('Start fresh for a new client');
  BooksPage.Add('Keep the current business and update FM Solutions');
  BooksPage.SelectedValueIndex := -1;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if Assigned(BooksPage) then
    if (CurPageID = BooksPage.ID) and (BooksPage.SelectedValueIndex < 0) then begin
      MsgBox('Choose a new client or keep the current business.', mbInformation, MB_OK);
      Result := False;
    end;
end;
#endif

function CreateMaintenanceMutex(Attributes: Integer; InitialOwner: Boolean; Name: String): THandle;
  external 'CreateMutexW@kernel32.dll stdcall';
function CloseMaintenanceHandle(Handle: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

function BeginMaintenance(): Boolean;
begin
  if MaintenanceLock = 0 then
    MaintenanceLock := CreateMaintenanceMutex(0, False, 'Global\FM Solutions Desktop Maintenance');
  Result := MaintenanceLock <> 0;
end;

procedure EndMaintenance();
begin
  if MaintenanceLock <> 0 then begin
    CloseMaintenanceHandle(MaintenanceLock);
    MaintenanceLock := 0;
  end;
end;

function AppDirectory(Param: String): String;
begin
#ifdef DatabaseRepair
  Result := ExpandConstant('{autopf}\FM Solutions');
#else
  Result := ExpandConstant('{app}');
#endif
end;

function CanOpenApp(): Boolean;
begin
  Result := DatabaseReady;
end;

procedure LogMaintenance(const Line: String; const Error, FirstLine: Boolean);
begin
  Log(Line);
  if Pos('FM Solutions setup: ', Line) = 1 then
    DatabaseError := Copy(Line, Length('FM Solutions setup: ') + 1, Length(Line));
end;

function Maintenance(const Action: String): Boolean;
var
  ExitCode: Integer;
  Params, ProgramPath: String;
begin
  DatabaseError := '';
  Params := Action + ' --app ' + AddQuotes(AppDirectory(''));
  if Action = 'install' then begin
    Params := Params + ' --seed ' + AddQuotes(ExpandConstant('{tmp}\fm-seed'));
#ifndef DatabaseRepair
    if Assigned(BooksPage) then
      if BooksPage.SelectedValueIndex = 0 then
        Params := Params + ' --fresh-client';
#endif
  end;
#ifdef DatabaseRepair
  ProgramPath := ExpandConstant('{tmp}\fm-maintenance\FM Solutions Maintenance.exe');
#else
  if Action = 'prepare' then
    ProgramPath := ExpandConstant('{tmp}\fm-maintenance\FM Solutions Maintenance.exe')
  else
    ProgramPath := AppDirectory('') + '\maintenance\FM Solutions Maintenance.exe';
#endif
  Result := ExecAndLogOutput(ProgramPath,
    Params, '', SW_SHOWNORMAL, ewWaitUntilTerminated, ExitCode, @LogMaintenance) and (ExitCode = 0);
  if not Result and (DatabaseError = '') then
    DatabaseError := 'The database setup program could not finish. See the Setup log.';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
#ifdef DatabaseRepair
  if not FileExists(AppDirectory('') + '\postgres\bin\postgres.exe') or
      not FileExists(AppDirectory('') + '\app\FM Solutions.exe') then begin
    Result := 'Install FM Solutions before running Database Repair.';
    exit;
  end;
#endif
  ExtractTemporaryFiles('{tmp}\fm-maintenance\*');
  if not BeginMaintenance() then begin
    Result := 'Setup could not reserve the FM Solutions maintenance window.';
    exit;
  end;
  if not Maintenance('prepare') then begin
    EndMaintenance();
    Result := 'The database could not be prepared for this update.' + #13#10 + DatabaseError;
  end;
end;

function PostgresToolsAvailable(): Boolean;
var
  ExitCode: Integer;
begin
  Result := ExecAndLogOutput(AppDirectory('') + '\postgres\bin\postgres.exe', '--version',
    '', SW_SHOWNORMAL, ewWaitUntilTerminated, ExitCode, nil) and (ExitCode = 0);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ExitCode: Integer;
  RuntimeStarted, ToolsReady: Boolean;
begin
  if CurStep = ssPostInstall then begin
    ToolsReady := PostgresToolsAvailable();
    if not ToolsReady then begin
      RuntimeStarted := Exec(ExpandConstant('{tmp}\vc_redist.x64.exe'), '/install /quiet /norestart',
        '', SW_HIDE, ewWaitUntilTerminated, ExitCode);
      if RuntimeStarted then Log('Visual C++ runtime installer exit code: ' + IntToStr(ExitCode))
      else Log('Visual C++ runtime installer could not start. Windows error: ' + IntToStr(ExitCode));
      ToolsReady := PostgresToolsAvailable();
    end;
    if ToolsReady then
      DatabaseReady := Maintenance('install')
    else
      DatabaseError := 'PostgreSQL could not start after checking its Windows runtime. See the Setup log.';
    EndMaintenance();
    if not DatabaseReady then
      SuppressibleMsgBox('FM Solutions could not finish setting up its database.' + #13#10 +
        DatabaseError, mbError, MB_OK, IDOK);
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and not DatabaseReady then
    WizardForm.FinishedLabel.Caption := 'FM Solutions database setup is incomplete.' + #13#10 +
      DatabaseError + #13#10 + 'Click Finish to close Setup.';
end;

function GetCustomSetupExitCode(): Integer;
begin
  Result := 0;
  if not DatabaseReady then Result := 10;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usAppMutexCheck then begin
    { Upgraded installations can still have the old AppMutex in the uninstall log. }
    if not BeginMaintenance() then
      RaiseException('Uninstall could not reserve the FM Solutions maintenance window.');
    if not Maintenance('close-desktop') then begin
      EndMaintenance();
      RaiseException(DatabaseError);
    end;
  end else if CurUninstallStep = usUninstall then begin
    if not Maintenance('uninstall') then begin
      EndMaintenance();
      RaiseException(DatabaseError);
    end;
  end;
end;

procedure DeinitializeSetup();
begin
  EndMaintenance();
end;

procedure DeinitializeUninstall();
begin
  EndMaintenance();
end;
