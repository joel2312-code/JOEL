; JOEL's setup wizard (Inno Setup 6.7+). Build it with:  python installer/build.py

; ---- The look. Change it here and the whole wizard follows. ----
#define Back "#0b0708"
#define Line "#2b1c1d"
#define Accent "#ff3b30"
#define Bright "#f6f1f0"
#define Soft "#a89b99"
#define Track "#2b1c1d"
#define Display "Geist SemiBold"

[Setup]
AppId={{6E0C1B52-7C0B-4B8E-9C1D-0A5B6B7E4A21}
AppName=JOEL
AppVersion={#Version}
AppVerName=JOEL {#Version}
AppPublisherURL=https://joel-assistant.github.io
AppSupportURL=https://joel-assistant.github.io
VersionInfoVersion={#Version}
DefaultDirName={code:DefaultFolder}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableWelcomePage=no
DisableDirPage=no
DisableProgramGroupPage=yes
DisableReadyPage=yes
DirExistsWarning=no
AllowCancelDuringInstall=no
CloseApplications=no
OutputBaseFilename=JOEL Setup
SetupIconFile={#Work}\payload\assets\joel.ico
UninstallDisplayIcon={app}\assets\joel.ico
UninstallDisplayName=JOEL
WizardStyle=modern dark hidebevels
WizardStyleFile={#Work}\joel.vsf
WizardBackColor={#Back}
WizardSizePercent=125,105
WizardImageFile=
WizardSmallImageFile=
#ifdef Fast
Compression=zip/1
#else
Compression=lzma2/max
SolidCompression=yes
#endif

[Messages]
SetupWindowTitle=JOEL Setup
ClickNext=
WelcomeLabel1=Let's get JOEL on this PC.
WelcomeLabel2=He's a voice assistant that lives on your desktop. Setup takes about a minute, and everything he needs is already in this file.%n%nYou won't need an administrator password.
WizardSelectDir=Where should he live?
SelectDirDesc=The usual place is fine for almost everyone.
SelectDirLabel3=JOEL goes into this folder, together with his memory and settings.
SelectDirBrowseLabel=To pick a different one, click Browse.
WizardSelectTasks=How will you open him?
SelectTasksDesc=You can change these later.
SelectTasksLabel2=JOEL is always in the Start menu. You can also have:
ButtonInstall=&Install
WizardInstalling=Moving in.
InstallingLabel=JOEL's files are being copied to this PC.
FinishedHeadingLabel=He's ready.
FinishedLabel=JOEL is installed.
FinishedLabelNoIcons=JOEL is installed.
ClickFinish=First he'll ask for an AI key, and show you where to get a free one.

[Tasks]
Name: desktop; Description: "An icon on the desktop"
Name: startup; Description: "JOEL opening by himself when I sign in to Windows"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\venv"; Check: IsJoelFolder
Type: filesandordirs; Name: "{app}\python"; Check: IsJoelFolder
Type: filesandordirs; Name: "{app}\app\__pycache__"; Check: IsJoelFolder

[Files]
; First, so that setup can open them without unpacking everything else.
Source: "finish_setup.py"; Flags: dontcopy
Source: "art\*"; Flags: dontcopy
; User data: data\ is never touched except for the speech models, which are part of JOEL.
Source: "{#Work}\payload\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\JOEL"; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: """{app}\supervisor.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\joel.ico"; Comment: "J.O.E.L. voice assistant"
Name: "{userdesktop}\JOEL"; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: """{app}\supervisor.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\joel.ico"; Comment: "J.O.E.L. voice assistant"; Tasks: desktop

[Run]
Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: """{app}\supervisor.py"""; WorkingDir: "{app}"; Description: "Open JOEL now"; Flags: postinstall nowait skipifsilent; Check: PartsWork

[UninstallDelete]
Type: filesandordirs; Name: "{app}\venv"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\plugins"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: files; Name: "{app}\*.log"
Type: files; Name: "{userstartup}\JOEL.bat"
Type: dirifempty; Name: "{app}"

[Code]

var
  NamesPage: TInputQueryWizardPage;
  Preview: TNewStaticText;
  StepLabels: array [0..4] of TNewStaticText;
  Marker, Track, Bar: TBitmapImage;
  Extras: String;
  Updating, Healthy: Boolean;

function AddFont(Name: String; Flags, Reserved: LongWord): Integer;
  external 'AddFontResourceExW@gdi32.dll stdcall';
function RemoveFont(Name: String; Flags, Reserved: LongWord): Boolean;
  external 'RemoveFontResourceExW@gdi32.dll stdcall';

function JoelIn(Folder: String): Boolean;
begin
  Result := FileExists(AddBackslash(Folder) + 'supervisor.py') and
    (FileExists(AddBackslash(Folder) + 'app\joel.py') or FileExists(AddBackslash(Folder) + 'joel.py'));
end;

function IsJoelFolder: Boolean;
begin
  Result := Updating;
end;

function PartsWork: Boolean;
begin
  Result := Healthy;
end;

{ An older JOEL (from "Install JOEL.bat" or the ZIP) is found through his own shortcut, so setup updates him
  where he is instead of adding a second copy. }
function DefaultFolder(Param: String): String;
var
  Shell, Link: Variant;
  Places: array of String;
  I: Integer;
begin
  Result := ExpandConstant('{localappdata}\JOEL');
  if JoelIn(Result) then
    exit;
  Places := [ExpandConstant('{userprograms}\JOEL.lnk'), ExpandConstant('{userdesktop}\JOEL.lnk')];
  for I := 0 to GetArrayLength(Places) - 1 do
    if FileExists(Places[I]) then
      try
        Shell := CreateOleObject('WScript.Shell');
        Link := Shell.CreateShortcut(Places[I]);
        if JoelIn(Link.WorkingDirectory) then
        begin
          Result := Link.WorkingDirectory;
          exit;
        end;
      except
        Log('Could not read a shortcut: ' + GetExceptionMessage);
      end;
end;

{ The same rule JOEL's own settings use: "Hey Friday" becomes "Friday"; letters, spaces, '' and - only. }
function CleanName(Text: String): String;
var
  Low: String;
begin
  Result := Trim(Text);
  Low := Lowercase(Result);
  if Pos('hey ', Low) = 1 then
    Result := Trim(Copy(Result, 5, 100));
end;

function GoodName(Text: String): Boolean;
var
  I: Integer;
begin
  Result := (Length(Text) >= 2) and (Length(Text) <= 30);
  for I := 1 to Length(Text) do
    if not (((Text[I] >= 'a') and (Text[I] <= 'z')) or ((Text[I] >= 'A') and (Text[I] <= 'Z')) or
      ((I > 1) and ((Text[I] = ' ') or (Text[I] = '-') or (Text[I] = '''')))) then
      Result := False;
end;

procedure ShowPreview(Sender: TObject);
var
  You, Him: String;
begin
  You := Trim(NamesPage.Values[0]);
  Him := CleanName(NamesPage.Values[1]);
  if Him = '' then
    Him := 'Joel';
  Preview.Caption := '"Hey ' + Him + ', are you there?"' + #13#10;
  if You = '' then
    Preview.Caption := Preview.Caption + '"Always."'
  else
    Preview.Caption := Preview.Caption + '"Always, ' + You + '."';
end;

function ColourOf(Web: String): TColor;  { "#rrggbb" }
begin
  Result := StrToInt('$' + Copy(Web, 6, 2) + Copy(Web, 4, 2) + Copy(Web, 2, 2));
end;

function Block(Page: TWinControl; Left, Top, Width, Height: Integer; Colour: String): TBitmapImage;
begin
  Result := TBitmapImage.Create(WizardForm);
  Result.Parent := Page;
  Result.SetBounds(Left, Top, Width, Height);
  Result.Bitmap.Width := 1;
  Result.Bitmap.Height := 1;
  Result.Bitmap.Canvas.Pixels[0, 0] := ColourOf(Colour);
  Result.Stretch := True;
end;

procedure Paint(Text: TNewStaticText; Colour: String);
begin
  Text.StyleElements := [seClient, seBorder];
  Text.Font.Color := ColourOf(Colour);
end;

procedure UseDisplay(Text: TNewStaticText; Size: Integer);
begin
  Text.Font.Name := '{#Display}';
  Text.Font.Style := [];
  Text.Font.Size := Size;
  Paint(Text, '{#Bright}');
end;

{ Pictures come in several sizes, so they stay sharp however large Windows draws things. }
function Picture(Page: TWinControl; Name: String; Left, Top, Width, Height: Integer): TBitmapImage;
var
  Sizes: array of Integer;
  I, Size: Integer;
begin
  Sizes := [100, 125, 150, 175, 200, 250, 300];
  Size := 300;
  for I := GetArrayLength(Sizes) - 1 downto 0 do
    if ScaleX(100) <= Sizes[I] then
      Size := Sizes[I];
  Name := Name + '-' + IntToStr(Size) + '.png';
  if not FileExists(ExpandConstant('{tmp}\') + Name) then
    ExtractTemporaryFile(Name);
  Result := TBitmapImage.Create(WizardForm);
  Result.Parent := Page;
  Result.PngImage.LoadFromFile(ExpandConstant('{tmp}\') + Name);
  Result.Stretch := True;
  Result.SetBounds(Left, Top, ScaleX(Width), ScaleY(Height));
end;

procedure Galaxy(Page: TWinControl; Top: Integer);
begin
  Picture(Page, 'galaxy', (Page.ClientWidth - ScaleX(300)) div 2, ScaleY(Top), 300, 200);
end;

procedure Place(Control: TControl; Top, Height: Integer);
begin
  Control.SetBounds(ScaleX(32), ScaleY(Top), WizardForm.OuterNotebook.Width - ScaleX(64), ScaleY(Height));
end;

procedure ShowStep(Current: Integer);
var
  I: Integer;
begin
  for I := 0 to 4 do
    if I = Current then
      Paint(StepLabels[I], '{#Bright}')
    else
      Paint(StepLabels[I], '{#Soft}');
  Marker.Top := StepLabels[Current].Top;
end;

procedure Arrange;
var
  I, Side, Shift: Integer;
  Names: array of String;
begin
  Side := ScaleX(150);
  Block(WizardForm, Side - 1, 0, 1, WizardForm.ClientHeight, '{#Line}');
  Picture(WizardForm, 'brand', ScaleX(22), ScaleY(22), 93, 25);
  Marker := Block(WizardForm, 0, 0, ScaleX(3), ScaleY(18), '{#Accent}');
  Names := ['Welcome', 'Names', 'Folder', 'Shortcuts', 'Install'];
  for I := 0 to 4 do
  begin
    StepLabels[I] := TNewStaticText.Create(WizardForm);
    StepLabels[I].Parent := WizardForm;
    StepLabels[I].Font.Size := 10;
    StepLabels[I].Color := ColourOf('{#Back}');
    StepLabels[I].Caption := Names[I];
    StepLabels[I].Left := ScaleX(24);
    StepLabels[I].Top := ScaleY(78 + 32 * I);
  end;
  WizardForm.OuterNotebook.SetBounds(Side, 0, WizardForm.ClientWidth - Side, WizardForm.OuterNotebook.Height);
  WizardForm.WizardBitmapImage.Visible := False;
  WizardForm.WizardBitmapImage2.Visible := False;
  WizardForm.WizardSmallBitmapImage.Visible := False;

  UseDisplay(WizardForm.WelcomeLabel1, 22);
  UseDisplay(WizardForm.FinishedHeadingLabel, 22);
  UseDisplay(WizardForm.PageNameLabel, 20);
  Paint(WizardForm.WelcomeLabel2, '{#Soft}');
  Paint(WizardForm.FinishedLabel, '{#Soft}');
  Place(WizardForm.WelcomeLabel1, 20, 40);
  Place(WizardForm.WelcomeLabel2, 66, 62);
  Place(WizardForm.FinishedHeadingLabel, 20, 40);
  Place(WizardForm.FinishedLabel, 66, 50);
  Galaxy(WizardForm.WelcomePage, 126);
  Galaxy(WizardForm.FinishedPage, 138);

  WizardForm.MainPanel.SetBounds(0, 0, WizardForm.OuterNotebook.Width, ScaleY(86));
  Place(WizardForm.PageNameLabel, 20, 36);
  Place(WizardForm.PageDescriptionLabel, 58, 20);
  Paint(WizardForm.PageDescriptionLabel, '{#Soft}');
  Place(WizardForm.InnerNotebook, 96, 10);
  WizardForm.InnerNotebook.Height := WizardForm.OuterNotebook.Height - ScaleY(100);

  Shift := WizardForm.SelectDirLabel.Left;
  WizardForm.SelectDirBitmapImage.Visible := False;
  WizardForm.SelectDirLabel.Left := 0;
  WizardForm.SelectDirLabel.Width := WizardForm.SelectDirLabel.Width + Shift;

  Galaxy(WizardForm.InstallingPage, 44);
  WizardForm.FilenameLabel.Visible := False;
  WizardForm.ProgressGauge.Visible := False;
  Track := Block(WizardForm.InstallingPage, 0, ScaleY(34), WizardForm.InnerNotebook.Width, ScaleY(6), '{#Track}');
  Bar := Block(WizardForm.InstallingPage, 0, ScaleY(34), 1, ScaleY(6), '{#Accent}');
end;

procedure CurInstallProgressChanged(CurProgress, MaxProgress: Integer);
var
  Percent: Integer;
begin
  { The last bit fills once JOEL has been checked. }
  if MaxProgress <= 0 then
    exit;
  Percent := Round(95.0 * CurProgress / MaxProgress);
  Bar.Width := Track.Width * Percent div 100;
  WizardForm.StatusLabel.Caption := IntToStr(Percent) + '%';
end;

procedure InitializeWizard;
begin
  Healthy := True;
  ExtractTemporaryFile('Geist-SemiBold.ttf');
  ExtractTemporaryFile('Geist-Regular.ttf');
  AddFont(ExpandConstant('{tmp}\Geist-SemiBold.ttf'), 16, 0);  { 16: for this window only }
  AddFont(ExpandConstant('{tmp}\Geist-Regular.ttf'), 16, 0);
  Arrange;
  WizardForm.TasksList.Color := ColourOf('{#Back}');

  NamesPage := CreateInputQueryPage(wpWelcome, 'Make him yours.', 'Both can be changed later in Settings.', '');
  NamesPage.Add('What should he call you?', False);
  NamesPage.Add('What will you call him?', False);
  NamesPage.Values[1] := 'Joel';
  NamesPage.Edits[0].MaxLength := 40;
  NamesPage.Edits[1].MaxLength := 30;
  NamesPage.Edits[0].OnChange := @ShowPreview;
  NamesPage.Edits[1].OnChange := @ShowPreview;

  Preview := TNewStaticText.Create(NamesPage);
  Preview.Parent := NamesPage.Surface;
  Preview.Top := NamesPage.Edits[1].Top + NamesPage.Edits[1].Height + ScaleY(26);
  Preview.Width := NamesPage.SurfaceWidth;
  Preview.Height := ScaleY(70);
  Preview.AutoSize := False;
  Preview.WordWrap := True;
  UseDisplay(Preview, 18);
  ShowPreview(nil);
end;

procedure DeinitializeSetup;
begin
  RemoveFont(ExpandConstant('{tmp}\Geist-SemiBold.ttf'), 16, 0);
  RemoveFont(ExpandConstant('{tmp}\Geist-Regular.ttf'), 16, 0);
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  { Someone updating has already chosen these. }
  Result := (PageID = NamesPage.ID) and FileExists(AddBackslash(WizardDirValue) + 'data\settings.json');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = NamesPage.ID) and not GoodName(CleanName(NamesPage.Values[1])) then
  begin
    MsgBox('He listens for his name, so it needs 2 to 30 letters from A to Z. Spaces are fine.', mbInformation, MB_OK);
    Result := False;
  end;
  if (CurPageID = wpSelectDir) and not JoelIn(WizardDirValue) and DirExists(WizardDirValue) and
    (DirExists(AddBackslash(WizardDirValue) + 'app') or DirExists(AddBackslash(WizardDirValue) + 'python') or
     DirExists(AddBackslash(WizardDirValue) + 'venv')) then
  begin
    MsgBox('Another program is already using that folder. Please pick an empty one.', mbInformation, MB_OK);
    Result := False;
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  case CurPageID of
    wpWelcome: ShowStep(0);
    NamesPage.ID: ShowStep(1);
    wpSelectDir: ShowStep(2);
    wpSelectTasks: ShowStep(3);
  else
    ShowStep(4);
  end;
  if (CurPageID = wpFinished) and Updating and Healthy then
    WizardForm.FinishedLabel.Caption := 'JOEL is up to date. His memory, your settings and your keys are just as you left them.';
  if CurPageID = wpFinished then
    Place(WizardForm.RunList, 116, 22);  { Inno moves it just before this. }
  if CurPageID = wpSelectTasks then
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall);
  if (CurPageID = wpSelectTasks) and FileExists(ExpandConstant('{userstartup}\JOEL.bat')) then
    WizardSelectTasks('startup');
end;

{ Asks a running JOEL to close himself, the same way his tray icon does. }
function CloseJoel(Folder: String): Boolean;
var
  I: Integer;
begin
  Result := True;
  if not CheckForMutexes('JOEL_supervisor,JOEL_single_instance') then
    exit;
  SaveStringToFile(AddBackslash(Folder) + 'data\control_quit', '1', False);
  for I := 1 to 40 do
  begin
    Sleep(500);
    if not CheckForMutexes('JOEL_supervisor,JOEL_single_instance') then
    begin
      Sleep(1000);
      exit;
    end;
  end;
  DeleteFile(AddBackslash(Folder) + 'data\control_quit');
  Result := False;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  App, Packages: String;
begin
  App := WizardDirValue;
  Updating := JoelIn(App);
  if not CloseJoel(App) then
  begin
    Result := 'JOEL is still open. Right-click his icon near the clock, choose Quit JOEL, then try again.';
    exit;
  end;
  if Updating then
  begin
    CopyFile(App + '\config.py', ExpandConstant('{tmp}\old_config.py'), False);
    Packages := App + '\venv\Lib\site-packages\';
    if DirExists(Packages + 'playwright') then
      Extras := Extras + 'playwright,';
    if DirExists(Packages + 'anthropic') then
      Extras := Extras + 'anthropic,';
  end;
end;

{ Older versions kept JOEL's code in his main folder. Those copies are removed, only where app\ has the same file. }
procedure RemoveOldCopies(App: String);
var
  Found: TFindRec;
begin
  if FindFirst(App + '\app\*', Found) then
    try
      repeat
        if Found.Attributes and FILE_ATTRIBUTE_DIRECTORY = 0 then
          DeleteFile(App + '\' + Found.Name);
      until not FindNext(Found);
    finally
      FindClose(Found);
    end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  App, Args: String;
  Code: Integer;
  Names: TArrayOfString;
begin
  if CurStep <> ssPostInstall then
    exit;
  App := ExpandConstant('{app}');
  WizardForm.StatusLabel.Caption := 'Checking that he works on this PC...';
  if Updating then
    RemoveOldCopies(App);
  ForceDirectories(App + '\data');
  { Tells JOEL that his shortcuts exist, so he doesn't add a desktop icon that wasn't wanted. }
  SaveStringToFile(App + '\data\joel_shortcuts_created_v2', 'ok', False);

  Healthy := Exec(App + '\python\python.exe', '-I -m venv --without-pip "' + App + '\venv"', App, SW_HIDE,
    ewWaitUntilTerminated, Code) and (Code = 0);
  if Healthy then
  begin
    ExtractTemporaryFile('finish_setup.py');
    Args := '-X utf8 "' + ExpandConstant('{tmp}\finish_setup.py') + '" --base "' + App + '"';
    if not FileExists(App + '\data\settings.json') then
    begin
      Names := [Trim(NamesPage.Values[0]), CleanName(NamesPage.Values[1])];
      SaveStringsToUTF8File(ExpandConstant('{tmp}\names.txt'), Names, False);
      Args := Args + ' --names "' + ExpandConstant('{tmp}\names.txt') + '"';
    end;
    if Updating then
      Args := Args + ' --old-config "' + ExpandConstant('{tmp}\old_config.py') + '"';
    if WizardIsTaskSelected('startup') then
      Args := Args + ' --startup on'
    else if not WizardSilent then
      Args := Args + ' --startup off';
    if Extras <> '' then
      Args := Args + ' --extras ' + Extras;
    Healthy := Exec(App + '\venv\Scripts\python.exe', Args, App, SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
  end;
  if Healthy then
  begin
    Bar.Width := Track.Width;
    if FileExists(ExpandConstant('{tmp}\names.txt')) then
      WizardForm.FinishedHeadingLabel.Caption := CleanName(NamesPage.Values[1]) + ' is ready.';
  end
  else
  begin
    WizardForm.FinishedHeadingLabel.Caption := 'Something didn''t work.';
    SuppressibleMsgBox('JOEL was copied, but part of him didn''t start on this PC. The details are in ' + App +
      '\setup.log.', mbError, MB_OK, IDOK);
  end;
end;

function InitializeUninstall: Boolean;
begin
  Result := CloseJoel(ExpandConstant('{app}'));
  if not Result then
    SuppressibleMsgBox('JOEL is still open. Right-click his icon near the clock, choose Quit JOEL, then try again.',
      mbInformation, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step <> usUninstall then
    exit;
  if SuppressibleMsgBox('Keep JOEL''s memory, settings and AI keys, in case he comes back?' + #13#10#13#10 +
    'No deletes them from this PC for good.', mbConfirmation, MB_YESNO, IDYES) = IDNO then
  begin
    DelTree(ExpandConstant('{app}\data'), True, True, True);
    DeleteFile(ExpandConstant('{app}\.env'));
  end;
end;
