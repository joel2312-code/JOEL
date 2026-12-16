; ======================================================================================
;  JOEL setup wizard (Inno Setup 6.3 or newer).
;
;  Build it:  double-click build_installer.bat in the JOEL folder, or push a tag like v1.2.0 and let
;             GitHub build it (.github/workflows/installer.yml). The result is dist\JOEL-Setup.exe.
;
;  What the wizard does:
;    Welcome > Licence > Folder > Options (shortcut, start at login, web browser) > Personalise
;    (wake word, what JOEL calls you) > Install > Finish ("Start JOEL now").
;    It installs JOEL per user (no admin rights), installs Python 3.12 if there's no suitable Python,
;    builds JOEL's Python environment, and on uninstall asks whether to keep your settings and memories.
;    Running a newer JOEL-Setup.exe over an older install updates it and keeps everything you set.
; ======================================================================================

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define PythonVersion "3.12.10"

[Setup]
AppId={{8F3C2B71-5D4E-4A8B-9C61-2E7F0A1D9B35}
AppName=JOEL
AppVersion={#AppVersion}
AppVerName=JOEL {#AppVersion}
AppPublisher=JOEL project
AppPublisherURL=https://github.com/joel2312-code/JOEL
AppSupportURL=https://github.com/joel2312-code/JOEL/issues
AppUpdatesURL=https://github.com/joel2312-code/JOEL/releases
SourceDir=..
OutputDir=dist
OutputBaseFilename=JOEL-Setup
SetupIconFile=installer\joel.ico
LicenseFile=LICENSE
DefaultDirName={autopf}\JOEL
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible or arm64
ArchitecturesInstallIn64BitMode=x64compatible or arm64
MinVersion=10.0
CloseApplications=no
SetupLogging=yes
UninstallDisplayIcon={app}\joel.ico
UninstallDisplayName=JOEL voice assistant

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"

[Messages]
WelcomeLabel2=This will install [name/ver], your voice assistant, on this computer.%n%nYou'll need an internet connection: Setup downloads the parts JOEL needs (and Python, if it isn't installed). It takes about 3-5 minutes.%n%nNo administrator rights are needed.

[Tasks]
Name: "desktopicon"; Description: "Put a JOEL shortcut on the &Desktop"
Name: "startup"; Description: "&Start JOEL when I log in to Windows"; Flags: unchecked
Name: "webbrowser"; Description: "Install JOEL's own &web browser for web tasks (about 150 MB extra)"; Flags: unchecked

[Files]
; JOEL's files. Your data (settings, memories), keys and the Python environment are never part of the
; installer, so updating never overwrites them.
Source: "*"; DestDir: "{app}"; Excludes: "\venv,\data,\.env,\.git,\.github,__pycache__,\_backup*,\dist,\installer,\tests,*.log,*.bak,*.pid,*.command,*.sh"; Flags: recursesubdirs createallsubdirs ignoreversion
; The speech detector's model lives in data\models (data itself is excluded above).
Source: "data\models\*"; DestDir: "{app}\data\models"; Flags: ignoreversion
Source: "installer\joel.ico"; DestDir: "{app}"; Flags: ignoreversion

[Dirs]
Name: "{app}\data"

[Icons]
Name: "{autoprograms}\JOEL"; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: """{app}\supervisor.py"""; WorkingDir: "{app}"; IconFilename: "{app}\joel.ico"; Comment: "J.O.E.L. voice assistant"
Name: "{autodesktop}\JOEL"; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: """{app}\supervisor.py"""; WorkingDir: "{app}"; IconFilename: "{app}\joel.ico"; Comment: "J.O.E.L. voice assistant"; Tasks: desktopicon

[Run]
Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: """{app}\supervisor.py"""; WorkingDir: "{app}"; Description: "Start JOEL now"; Flags: postinstall nowait skipifsilent; Check: SetupSucceeded

[UninstallDelete]
Type: filesandordirs; Name: "{app}\venv"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: files; Name: "{app}\*.log"
Type: files; Name: "{userstartup}\JOEL.bat"

[Code]
var
  DownloadPage: TDownloadWizardPage;
  PersonalPage: TInputQueryWizardPage;
  WorkPage: TOutputProgressWizardPage;
  PythonExe: String;
  SetupOK: Boolean;
  PersonalShown: Boolean;
  LogLines: TStringList;
  CurrentTask: String;
  Steps: Integer;

const
  ProgressSteps = 70;  { roughly how many "Collecting ..." lines pip prints for JOEL's parts }

{ ---------------------------------------------------------------- finding Python 3.10-3.13 }

function PythonFromKey(const RootKey: Integer; const Version: String): String;
var
  Key, Path: String;
begin
  Result := '';
  Key := 'Software\Python\PythonCore\' + Version + '\InstallPath';
  if RegQueryStringValue(RootKey, Key, 'ExecutablePath', Path) and FileExists(Path) then
    Result := Path
  else if RegQueryStringValue(RootKey, Key, '', Path) and FileExists(AddBackslash(Path) + 'python.exe') then
    Result := AddBackslash(Path) + 'python.exe';
end;

function PythonFor(const Version: String): String;
begin
  Result := PythonFromKey(HKCU, Version);
  if (Result = '') and IsWin64 then
    Result := PythonFromKey(HKLM64, Version);
  if Result = '' then
    Result := PythonFromKey(HKLM, Version);
end;

function FindPython: String;
var
  I: Integer;
  Version, Suffix: String;
begin
  Result := '';
  { JOEL's parts aren't all available for Python 3.14+ yet, and 32-bit Python lacks some of them. }
  if IsArm64 then Suffix := '-arm64' else Suffix := '';
  for I := 0 to 3 do begin
    case I of
      0: Version := '3.12';
      1: Version := '3.11';
      2: Version := '3.13';
    else
      Version := '3.10';
    end;
    Result := PythonFor(Version + Suffix);
    if (Result = '') and (Suffix <> '') then
      Result := PythonFor(Version);
    if Result <> '' then
      Exit;
  end;
  if FileExists(ExpandConstant('{localappdata}\Programs\Python\Python312\python.exe')) then
    Result := ExpandConstant('{localappdata}\Programs\Python\Python312\python.exe');
end;

function PythonInstallerUrl: String;
begin
  if IsArm64 then
    Result := 'https://www.python.org/ftp/python/{#PythonVersion}/python-{#PythonVersion}-arm64.exe'
  else
    Result := 'https://www.python.org/ftp/python/{#PythonVersion}/python-{#PythonVersion}-amd64.exe';
end;

{ ---------------------------------------------------------------- stopping a running JOEL }

procedure StopJoel;
var
  Params: String;
  Code: Integer;
begin
  if not DirExists(ExpandConstant('{app}\venv')) then
    Exit;
  { Everything JOEL runs (supervisor, JOEL himself) uses the pythonw.exe inside his venv folder. }
  Params := '-NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | ' +
    'Where-Object { $_.ExecutablePath -like ''' + ExpandConstant('{app}') + '\venv\*'' } | ' +
    'ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"';
  Exec('powershell.exe', Params, '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

{ ---------------------------------------------------------------- wizard pages }

procedure InitializeWizard;
begin
  PersonalPage := CreateInputQueryPage(wpSelectTasks, 'Personalise JOEL',
    'How would you like to talk to JOEL?',
    'You can change both of these later in JOEL''s Settings.');
  PersonalPage.Add('&Wake word (you''ll say "Hey ..." to wake him):', False);
  PersonalPage.Add('What should JOEL &call you? (e.g. sir, ma''am, or your first name)', False);
  PersonalPage.Values[0] := 'Joel';
  PersonalPage.Values[1] := 'sir';

  DownloadPage := CreateDownloadPage('Downloading Python',
    'JOEL runs on Python, which isn''t on this computer yet. Downloading Python {#PythonVersion}...', nil);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;

  WorkPage := CreateOutputProgressPage('Setting up JOEL',
    'Downloading and installing JOEL''s parts. This takes a few minutes - you can leave it running.');

  LogLines := TStringList.Create;
end;

procedure DeinitializeSetup;
begin
  if LogLines <> nil then
    LogLines.Free;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  { Updating an existing install: keep the wake word and name already chosen. }
  if PageID = PersonalPage.ID then
    Result := FileExists(AddBackslash(WizardDirValue) + 'data\settings.json');
end;

function IsValidWakeWord(const S: String): Boolean;
var
  I: Integer;
  C: Char;
begin
  Result := (Length(S) >= 2) and (Length(S) <= 30);
  for I := 1 to Length(S) do begin
    C := S[I];
    if not (((C >= 'A') and (C <= 'Z')) or ((C >= 'a') and (C <= 'z')) or
            ((I > 1) and ((C = ' ') or (C = '-')))) then
      Result := False;
  end;
end;

function CleanWakeWord(S: String): String;
begin
  S := Trim(S);
  if CompareText(Copy(S, 1, 4), 'hey ') = 0 then
    S := Trim(Copy(S, 5, Length(S)));
  Result := S;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Title: String;
begin
  Result := True;

  if CurPageID = PersonalPage.ID then begin
    PersonalPage.Values[0] := CleanWakeWord(PersonalPage.Values[0]);
    if not IsValidWakeWord(PersonalPage.Values[0]) then begin
      MsgBox('Please choose a wake word of 2-30 letters (spaces and hyphens are fine), for example Joel, Friday or Computer.',
        mbError, MB_OK);
      Result := False;
      Exit;
    end;
    Title := Copy(Trim(PersonalPage.Values[1]), 1, 40);
    StringChangeEx(Title, '"', '', True);  { it's passed on a command line }
    StringChangeEx(Title, '\', '', True);
    if Title = '' then
      Title := 'sir';
    PersonalPage.Values[1] := Title;
    PersonalShown := True;
  end;

  if CurPageID = wpReady then begin
    PythonExe := FindPython;
    if PythonExe = '' then begin
      DownloadPage.Clear;
      DownloadPage.Add(PythonInstallerUrl, 'python-setup.exe', '');
      DownloadPage.Show;
      try
        try
          DownloadPage.Download;
        except
          if not DownloadPage.AbortedByUser then
            SuppressibleMsgBox('Python couldn''t be downloaded: ' + GetExceptionMessage + #13#10#13#10 +
              'Check your internet connection and try again.', mbCriticalError, MB_OK, IDOK);
          Result := False;
        end;
      finally
        DownloadPage.Hide;
      end;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopJoel;  { updating while JOEL runs would leave him half old, half new }
  Result := '';
end;

{ ---------------------------------------------------------------- the setup work (after copying files) }

procedure OnLog(const S: String; const Error, FirstLine: Boolean);
var
  Line: String;
begin
  LogLines.Add(S);
  Line := Trim(S);
  if Line = '' then
    Exit;
  if Pos('Collecting ', Line) = 1 then begin
    Steps := Steps + 1;
    if Steps > ProgressSteps - 5 then
      Steps := ProgressSteps - 5;
    WorkPage.SetProgress(Steps, ProgressSteps);
  end;
  WorkPage.SetText(CurrentTask, Copy(Line, 1, 140));
end;

function RunStep(const Task, Exe, Params: String): Boolean;
var
  Code: Integer;
begin
  CurrentTask := Task;
  WorkPage.SetText(Task, '');
  LogLines.Add('> "' + Exe + '" ' + Params);
  try
    Result := ExecAndLogOutput(Exe, Params, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code, @OnLog)
      and (Code = 0);
  except
    LogLines.Add('! ' + GetExceptionMessage);
    Result := False;
  end;
  if not Result then
    LogLines.Add('! failed (exit code ' + IntToStr(Code) + ')');
end;

function DoSetupWork(var Problem: String): Boolean;
var
  Venv, Params: String;
  Code: Integer;
begin
  Result := False;
  Venv := ExpandConstant('{app}\venv\Scripts\python.exe');

  { 1. Python }
  if PythonExe = '' then begin
    CurrentTask := 'Installing Python {#PythonVersion} (just for you)...';
    WorkPage.SetText(CurrentTask, '');
    Exec(ExpandConstant('{tmp}\python-setup.exe'),
      '/quiet InstallAllUsers=0 PrependPath=1 Include_test=0 Include_doc=0', '', SW_HIDE, ewWaitUntilTerminated, Code);
    LogLines.Add('Python installer exit code ' + IntToStr(Code));
    PythonExe := FindPython;
    if PythonExe = '' then begin
      Problem := 'Python couldn''t be installed.';
      Exit;
    end;
  end;
  LogLines.Add('Python: ' + PythonExe);
  WorkPage.SetProgress(3, ProgressSteps);

  { 2. JOEL's own Python environment (reused when updating, rebuilt if broken) }
  if FileExists(Venv) and not RunStep('Checking JOEL''s Python environment...', Venv, '-c "import sys"') then
    DelTree(ExpandConstant('{app}\venv'), True, True, True);
  if not FileExists(Venv) then
    if not RunStep('Creating JOEL''s Python environment...', PythonExe,
                   '-m venv "' + ExpandConstant('{app}\venv') + '"') then begin
      Problem := 'JOEL''s Python environment couldn''t be created.';
      Exit;
    end;
  WorkPage.SetProgress(5, ProgressSteps);
  RunStep('Updating the package installer...', Venv, '-m pip install --upgrade pip --disable-pip-version-check');

  { 3. JOEL's parts }
  Steps := 5;
  if not RunStep('Downloading and installing JOEL''s parts...', Venv,
                 '-m pip install -r requirements.txt --disable-pip-version-check --progress-bar off') then begin
    Problem := 'Installing JOEL''s parts failed (often a dropped internet connection).';
    Exit;
  end;
  WorkPage.SetProgress(ProgressSteps - 4, ProgressSteps);

  { 4. Wake word and name (only on a fresh install - see ShouldSkipPage) }
  if PersonalShown then begin
    Params := '-c "import sys, config, prefs; prefs.update(config, {''WAKE_WORD'': sys.argv[1], ''USER_TITLE'': sys.argv[2]})" "' +
      PersonalPage.Values[0] + '" "' + PersonalPage.Values[1] + '"';
    RunStep('Saving your choices...', Venv, Params);
  end;

  { The installer makes the shortcuts itself (respecting the Desktop checkbox), so JOEL shouldn't add his own. }
  SaveStringToFile(ExpandConstant('{app}\data\joel_shortcuts_created_v2'), 'ok', False);

  { 5. Options }
  if WizardIsTaskSelected('startup') then
    RunStep('Adding JOEL to Windows start-up...', Venv, '-c "import startup; startup.enable()"');
  WorkPage.SetProgress(ProgressSteps - 2, ProgressSteps);
  if WizardIsTaskSelected('webbrowser') then begin
    if not (RunStep('Installing JOEL''s web browser...', Venv, '-m pip install playwright --disable-pip-version-check') and
            RunStep('Installing JOEL''s web browser...', Venv, '-m playwright install chromium')) then
      SuppressibleMsgBox('JOEL''s web browser couldn''t be installed, but everything else is fine. ' +
        'You can add it later by double-clicking install_browser.bat in the scripts folder inside JOEL''s folder.', mbInformation, MB_OK, IDOK);
  end;

  WorkPage.SetProgress(ProgressSteps, ProgressSteps);
  Result := True;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Problem: String;
begin
  if CurStep <> ssPostInstall then
    Exit;
  Steps := 0;
  WorkPage.SetProgress(0, ProgressSteps);
  WorkPage.Show;
  try
    SetupOK := DoSetupWork(Problem);
  finally
    LogLines.SaveToFile(ExpandConstant('{app}\install.log'));
    WorkPage.Hide;
  end;
  if not SetupOK then
    SuppressibleMsgBox(Problem + #13#10#13#10 +
      'JOEL''s files are installed, but he isn''t ready yet. Run JOEL-Setup again to finish - it picks up where it stopped.' + #13#10#13#10 +
      'Details: ' + ExpandConstant('{app}\install.log'), mbError, MB_OK, IDOK);
end;

function SetupSucceeded: Boolean;
begin
  Result := SetupOK;
end;

{ ---------------------------------------------------------------- uninstalling }

function InitializeUninstall: Boolean;
begin
  StopJoel;
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep <> usPostUninstall then
    Exit;
  if not (DirExists(ExpandConstant('{app}\data')) or FileExists(ExpandConstant('{app}\.env'))) then
    Exit;
  { Silent uninstalls keep your data; otherwise ask. }
  if (not UninstallSilent) and
     (MsgBox('Also delete your JOEL settings, memories and API keys?' + #13#10#13#10 +
             'Choose No to keep them, so a future reinstall picks up where you left off.',
             mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES) then
    DelTree(ExpandConstant('{app}'), True, True, True);
end;
