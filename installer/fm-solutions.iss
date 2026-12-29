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
Source: "{#Payload}\lan\*"; DestDir: "{app}\lan"; Flags: ignoreversion recursesubdirs createallsubdirs; Check: IsMainServer
Source: "{#Payload}\postgres\*"; DestDir: "{app}\postgres"; Flags: ignoreversion recursesubdirs createallsubdirs; Check: UsesLocalDatabase
Source: "{#Payload}\browser\*"; DestDir: "{app}\browser"; Excludes: "*.log"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif
Source: "{#Payload}\seed\shop-starting-data.dump"; DestDir: "{tmp}\fm-seed"; Flags: deleteafterinstall; Check: UsesLocalDatabase
Source: "{#Payload}\seed\seed-manifest.json"; DestDir: "{tmp}\fm-seed"; Flags: deleteafterinstall; Check: UsesLocalDatabase
Source: "{#Payload}\vc_redist.x64.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: UsesLocalDatabase

#ifndef DatabaseRepair
[InstallDelete]
; Only the frozen worker lives here. Server data is kept separately in ProgramData.
Type: files; Name: "{app}\lan\FM Solutions LAN Service.exe"; Check: not IsMainServer
Type: files; Name: "{app}\lan\FM Solutions LAN.exe"; Check: not IsMainServer
Type: filesandordirs; Name: "{app}\lan\_internal"; Check: not IsMainServer
Type: dirifempty; Name: "{app}\lan"; Check: not IsMainServer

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
  RolePage: TInputOptionWizardPage;
  BooksPage: TInputOptionWizardPage;

function SavedRole(): String;
var
  Value: AnsiString;
begin
  Result := 'standalone';
  if FileExists(ExpandConstant('{commonappdata}\FM Solutions\role.txt')) then begin
    if not LoadStringFromFile(ExpandConstant('{commonappdata}\FM Solutions\role.txt'), Value) then
      RaiseException('Could not read the FM Solutions installation type.');
    Result := Trim(String(Value));
    if (Result <> 'standalone') and (Result <> 'server') and (Result <> 'client') then
      RaiseException('The FM Solutions installation type is invalid.');
  end;
end;

function SelectedRole(): String;
begin
  if not Assigned(RolePage) then
    Result := SavedRole()
  else if RolePage.SelectedValueIndex = 2 then
    Result := 'client'
  else if RolePage.SelectedValueIndex = 1 then
    Result := 'server'
  else
    Result := 'standalone';
end;

function UsesLocalDatabase(): Boolean;
begin
  Result := SelectedRole() <> 'client';
end;

#ifndef DatabaseRepair
function IsMainServer(): Boolean;
begin
  Result := SelectedRole() = 'server';
end;

procedure InitializeWizard();
var
  Previous: String;
begin
  if WizardSilent then exit;
  Previous := SavedRole();
  RolePage := CreateInputOptionPage(wpWelcome, 'Installation type',
    'How will you use this computer?',
    'For several laptops, install Main Server on one computer first. ' +
    'Keep it awake and connect the other computers to the same private Wi-Fi network. ' +
    'A Client Computer keeps any previous books on disk but uses only the Main Server.',
    True, False);
  RolePage.Add('Standalone Computer  -  Keep the books on this PC only');
  RolePage.Add('Main Server  -  Keep the books here and share them over Wi-Fi');
  RolePage.Add('Client Computer  -  Connect to the Main Server');
  if Previous = 'client' then
    RolePage.SelectedValueIndex := 2
  else if Previous = 'server' then
    RolePage.SelectedValueIndex := 1
  else
    RolePage.SelectedValueIndex := 0;
  if not FileExists(ExpandConstant('{commonappdata}\FM Solutions\installation.json')) then exit;
  BooksPage := CreateInputOptionPage(RolePage.ID, 'Choose the business for this PC',
    'FM Solutions found an existing installation.',
    'A new client starts with empty books and requires activation and a new owner password. ' +
    'Setup saves a recovery copy of the previous business on this PC.',
    True, False);
  BooksPage.Add('Start fresh for a new client');
  BooksPage.Add('Update FM Solutions - Keep the current business and all entries');
  BooksPage.SelectedValueIndex := 1;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if Assigned(BooksPage) then
    if PageID = BooksPage.ID then
      Result := not UsesLocalDatabase();
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if Assigned(BooksPage) then
    if (CurPageID = BooksPage.ID) and (BooksPage.SelectedValueIndex < 0) then begin
      MsgBox('Choose a new client or keep the current business.', mbInformation, MB_OK);
      Result := False;
    end;
  if Assigned(BooksPage) then
    if (CurPageID = BooksPage.ID) and (BooksPage.SelectedValueIndex = 0) then
      Result := MsgBox('Start a NEW business with empty books? Choose No and select Update to continue using the current business.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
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
    Params := Params + ' --role ' + SelectedRole();
    if UsesLocalDatabase() then begin
      Params := Params + ' --seed ' + AddQuotes(ExpandConstant('{tmp}\fm-seed'));
      if Assigned(BooksPage) then
        if BooksPage.SelectedValueIndex = 0 then
          Params := Params + ' --fresh-client';
    end;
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
    DatabaseError := 'The maintenance program could not finish. See the Setup log.';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
#ifdef DatabaseRepair
  if not UsesLocalDatabase() then begin
    Result := 'Run Database Repair on the Main Server.';
    exit;
  end;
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
    ToolsReady := True;
    if UsesLocalDatabase() then ToolsReady := PostgresToolsAvailable();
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
      SuppressibleMsgBox('FM Solutions could not finish setup.' + #13#10 +
        DatabaseError, mbError, MB_OK, IDOK);
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
#ifndef DatabaseRepair
  if CurPageID = wpReady then begin
    if FileExists(ExpandConstant('{commonappdata}\FM Solutions\installation.json')) or
       FileExists(ExpandConstant('{commonappdata}\FM Solutions\role.txt')) then begin
      WizardForm.NextButton.Caption := '&Update';
      if Assigned(BooksPage) then
        if UsesLocalDatabase() and (BooksPage.SelectedValueIndex = 0) then
          WizardForm.NextButton.Caption := 'Start &fresh';
    end;
  end;
#endif
  if (CurPageID = wpFinished) and not DatabaseReady then
    WizardForm.FinishedLabel.Caption := 'FM Solutions setup is incomplete.' + #13#10 +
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
