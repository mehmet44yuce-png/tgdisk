; TgDisk kurulum programı (Inno Setup 6). packaging/build.py derler; elle:
;   ISCC.exe /DAppVersion=0.3.0/DWinFspUrl=... /DWinFspSha256=... /DWebView2Url=... tgdisk.iss
; Kullanıcı başına kurulum (yönetici izni gerekmez). WinFsp yalnız gerekirse indirilip
; kurulur (özeti doğrulanır, Windows izin ister). Veri klasörüne (%LOCALAPPDATA%\TgDisk)
; kurulum da kaldırma da dokunmaz.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\TgDisk"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif
#ifndef WinFspUrl
  #error WinFspUrl gerekli: packaging/build.py ile derleyin
#endif
#ifndef WinFspSha256
  #error WinFspSha256 gerekli: packaging/build.py ile derleyin
#endif
#ifndef WebView2Url
  #error WebView2Url gerekli: packaging/build.py ile derleyin
#endif

[Setup]
AppId={{6C3E2F1A-7B4D-4E8A-9C2B-1D5F3A7E9B40}
AppName=TgDisk
AppVersion={#AppVersion}
AppVerName=TgDisk {#AppVersion}
AppPublisher=TgDisk
AppPublisherURL=https://www.guvengroup.com.tr
AppCopyright=www.guvengroup.com.tr - Her hakkı saklıdır
DefaultDirName={localappdata}\Programs\TgDisk
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename=TgDisk-Kurulum-{#AppVersion}
SetupIconFile=..\tgdisk\gui\assets\tgdisk.ico
UninstallDisplayIcon={app}\TgDisk-Sihirbaz.exe
UninstallDisplayName=TgDisk
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; güncellemede açık TgDisk pencereleri (sürüm notu vb.) dosya kilidi bırakmasın
CloseApplications=yes

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"

[Messages]
; kurulum penceresinin sol alt köşesindeki yazı
BeveledLabel=www.guvengroup.com.tr · Her hakkı saklıdır

[InstallDelete]
; güncellemede eski kitaplıklar kalmasın
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; "TgDisk": sürücü açıksa Gezgin'de açar, kapalıysa başlatır, parola hatırlanmamışsa sihirbaz
Name: "{autoprograms}\TgDisk"; Filename: "{app}\TgDisk-Sihirbaz.exe"; Parameters: "--baslat"
Name: "{autoprograms}\TgDisk Kurulum Sihirbazı"; Filename: "{app}\TgDisk-Sihirbaz.exe"

[Run]
; açılış kaydı bu programınsa yeni sürüme göre yeniden yazılır (yoksa / başkasınınsa dokunulmaz)
Filename: "{app}\tgdisk.exe"; Parameters: "autostart refresh"; Flags: runhidden waituntilterminated
Filename: "{app}\TgDisk-Sihirbaz.exe"; Description: "TgDisk Kurulum Sihirbazı'nı aç"; Flags: postinstall nowait skipifsilent; Check: ShouldOpenWizard
Filename: "{app}\tgdisk.exe"; Parameters: "start"; Flags: runhidden waituntilterminated; Check: WasDriveRunning

[UninstallRun]
Filename: "{app}\tgdisk.exe"; Parameters: "stop --only-ours"; Flags: runhidden waituntilterminated; RunOnceId: "TgDiskStop"
Filename: "{app}\tgdisk.exe"; Parameters: "autostart off --only-ours"; Flags: runhidden waituntilterminated; RunOnceId: "TgDiskAutostartOff"

[UninstallDelete]
; yalnız kurulumun indirdiği WinFsp paketi; veri klasörü kalır
Type: files; Name: "{app}\winfsp.msi"

[Code]
const
  WebView2Guid = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

var
  DownloadPage: TDownloadWizardPage;
  DriveWasRunning: Boolean;
  NeedWinFsp: Boolean;
  NeedWebView2: Boolean;

function WinFspInstalled: Boolean;
begin
  Result := DirExists(ExpandConstant('{commonpf32}\WinFsp\bin')) or
            DirExists(ExpandConstant('{commonpf64}\WinFsp\bin'));
end;

function HasVersion(Root: Integer; Key: String): Boolean;
var
  V: String;
begin
  Result := RegQueryStringValue(Root, Key, 'pv', V) and (V <> '') and (V <> '0.0.0.0');
end;

function WebView2Installed: Boolean;
begin
  Result := HasVersion(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\' + WebView2Guid) or
            HasVersion(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\' + WebView2Guid);
end;

function ShouldOpenWizard: Boolean;
begin
  { ilk kurulumda katılma adımları, kurulu bilgisayarda sürücü durumu ve ayarları gösterilir;
    güncellemede açık sürücü zaten yeniden başlatılıyorsa sihirbaz açılmaz }
  Result := not DriveWasRunning;
end;

function WasDriveRunning: Boolean;
begin
  Result := DriveWasRunning;
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage(SetupMessage(msgWizardPreparing),
    'Gerekli bileşenler indiriliyor...', nil);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Rc: Integer;
begin
  Result := '';
  DriveWasRunning := False;
  { güncelleme: açık T: sürücüsü önce kapatılır (o an yüklenen dosya biter; kuyruktakiler
    bilgisayarda kalır ve yeniden açılışta gönderilir), sonra yeniden açılır }
  if FileExists(ExpandConstant('{app}\tgdisk.exe')) then
  begin
    if Exec(ExpandConstant('{app}\tgdisk.exe'), 'status --quiet', '', SW_HIDE, ewWaitUntilTerminated, Rc) and (Rc = 0) then
    begin
      { kullanıcı kurulumun neden beklediğini bilsin }
      SuppressibleMsgBox('T: sürücüsü kapatılacak; o an yüklenen dosya bitince kurulum devam ' +
        'edecek. Bu birkaç dakika sürebilir.', mbInformation, MB_OK, IDOK);
      { yalnız bu kurulumun sürücüsü kapatılır; başka kurulumunki (çıkış 4) açık kalır }
      DriveWasRunning := Exec(ExpandConstant('{app}\tgdisk.exe'), 'stop --only-ours', '', SW_HIDE,
        ewWaitUntilTerminated, Rc) and (Rc = 0);
    end;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID <> wpReady then
    Exit;
  NeedWinFsp := not WinFspInstalled;
  NeedWebView2 := not WebView2Installed;
  if not (NeedWinFsp or NeedWebView2) then
    Exit;
  DownloadPage.Clear;
  if NeedWinFsp then
    DownloadPage.Add('{#WinFspUrl}', 'winfsp.msi', '{#WinFspSha256}');
  if NeedWebView2 then
    DownloadPage.Add('{#WebView2Url}', 'MicrosoftEdgeWebview2Setup.exe', '');
  DownloadPage.Show;
  try
    try
      DownloadPage.Download;
    except
      if not DownloadPage.AbortedByUser then
        SuppressibleMsgBox('Bir bileşen indirilemedi: ' + GetExceptionMessage + #13#10 +
          'Kurulum sürecek; eksik bileşeni sihirbazın sonunda kurabilirsiniz.',
          mbError, MB_OK, IDOK);
      NeedWinFsp := NeedWinFsp and FileExists(ExpandConstant('{tmp}\winfsp.msi'));
      NeedWebView2 := NeedWebView2 and FileExists(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'));
    end;
  finally
    DownloadPage.Hide;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Rc: Integer;
  Msi: String;
begin
  if CurStep <> ssPostInstall then
    Exit;
  if NeedWebView2 and FileExists(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe')) then
  begin
    WizardForm.StatusLabel.Caption := 'Pencere bileşeni (WebView2) kuruluyor...';
    Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '',
      SW_HIDE, ewWaitUntilTerminated, Rc);
  end;
  if NeedWinFsp and FileExists(ExpandConstant('{tmp}\winfsp.msi')) then
  begin
    { sihirbazın "WinFsp'i kur" düğmesi de bu dosyayı kullanır }
    Msi := ExpandConstant('{app}\winfsp.msi');
    FileCopy(ExpandConstant('{tmp}\winfsp.msi'), Msi, False);
    WizardForm.StatusLabel.Caption := 'Sürücü bileşeni (WinFsp) kuruluyor. Windows izin isterse Evet''e basın...';
    if not ShellExec('runas', 'msiexec.exe', '/i "' + Msi + '" /qb', '', SW_SHOWNORMAL,
      ewWaitUntilTerminated, Rc) then
      Log('WinFsp kurulumu başlatılamadı ya da izin verilmedi');
  end;
end;

function InitializeUninstall: Boolean;
var
  Rc: Integer;
begin
  Result := True;
  { kaldırma, açık sürücünün o an yüklediği dosyayı bitirmesini bekler: önceden söylenir }
  if Exec(ExpandConstant('{app}\tgdisk.exe'), 'status --quiet', '', SW_HIDE, ewWaitUntilTerminated, Rc) and (Rc = 0) then
    SuppressibleMsgBox('T: sürücüsü kapatılacak; o an yüklenen dosya bitince kaldırma devam ' +
      'edecek. Gönderilmemiş dosyalar bu bilgisayarda kalır.', mbInformation, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then
    MsgBox('TgDisk kaldırıldı. Dosyalarınız Telegram''da; kasanız ve ayarlarınız ' +
      ExpandConstant('{localappdata}') + '\TgDisk klasöründe duruyor. ' +
      'Yeniden kurarsanız kaldığınız yerden devam eder.', mbInformation, MB_OK);
end;
