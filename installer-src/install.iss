[Setup]
AppId={{7B2E4C9E-4D7A-4F8B-A1E3-6C5B29A8E1D0}
AppName=Deep-Live-Cam Studio
AppVersion=1.0.0
AppPublisher=Deep-Live-Cam Community Edition (AGPL-3.0)
DefaultDirName={localappdata}\Programs\DeepLiveCamStudio
DefaultGroupName=Deep-Live-Cam Studio
OutputDir=Output
OutputBaseFilename=DeepLiveCam_Setup
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
SetupIconFile=icon.ico
LicenseFile=..\Deep-Live-Cam\LICENSE
InfoAfterFile=..\ThirdPartyNotices.txt
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon_studio"; Description: "Создать ярлык Deep-Live-Cam Studio на рабочем столе"; GroupDescription: "Ярлыки:"
Name: "desktopicon_classic"; Description: "Создать ярлык классического Desktop UI (PySide6)"; GroupDescription: "Ярлыки:"; Flags: unchecked
Name: "install_obs"; Description: "Проверить/установить OBS Studio (Виртуальная камера для Discord/Zoom)"; GroupDescription: "Дополнительные компоненты:"

[Dirs]
Name: "{app}\Deep-Live-Cam\models"

[Files]
Source: "setup.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "launcher.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\app_launcher.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\run_studio_app.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\run_web.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\run.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\setup_discord_vcam.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\ThirdPartyNotices.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\Deep-Live-Cam\modules\*"; DestDir: "{app}\Deep-Live-Cam\modules"; Excludes: "__pycache__,__pycache__\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\Deep-Live-Cam\locales\*"; DestDir: "{app}\Deep-Live-Cam\locales"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\Deep-Live-Cam\media\*.png"; DestDir: "{app}\Deep-Live-Cam\media"; Flags: ignoreversion
Source: "..\Deep-Live-Cam\run.py"; DestDir: "{app}\Deep-Live-Cam"; Flags: ignoreversion
Source: "..\Deep-Live-Cam\requirements.txt"; DestDir: "{app}\Deep-Live-Cam"; Flags: ignoreversion
Source: "..\Deep-Live-Cam\LICENSE"; DestDir: "{app}\Deep-Live-Cam"; Flags: ignoreversion
Source: "..\Deep-Live-Cam\README.md"; DestDir: "{app}\Deep-Live-Cam"; Flags: ignoreversion
Source: "..\Deep-Live-Cam\switch_states.json"; DestDir: "{app}\Deep-Live-Cam"; Flags: ignoreversion
Source: "..\Deep-Live-Cam\tkinter_fix.py"; DestDir: "{app}\Deep-Live-Cam"; Flags: ignoreversion
Source: "..\Deep-Live-Cam\run-cuda.bat"; DestDir: "{app}\Deep-Live-Cam"; Flags: ignoreversion
Source: "..\Deep-Live-Cam\run-directml.bat"; DestDir: "{app}\Deep-Live-Cam"; Flags: ignoreversion
Source: "..\backend\app\*"; DestDir: "{app}\backend\app"; Excludes: "__pycache__,__pycache__\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\backend\requirements.txt"; DestDir: "{app}\backend"; Flags: ignoreversion
Source: "..\frontend\dist\*"; DestDir: "{app}\frontend\dist"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Deep-Live-Cam Studio"; Filename: "powershell.exe"; \
  Parameters: "-WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\launcher.ps1"" -Mode studio"; \
  IconFilename: "{app}\icon.ico"; WorkingDir: "{app}"
Name: "{group}\Deep-Live-Cam Studio (Browser)"; Filename: "{app}\run_web.bat"; \
  IconFilename: "{app}\icon.ico"; WorkingDir: "{app}"
Name: "{group}\Deep-Live-Cam Classic (PySide6)"; Filename: "powershell.exe"; \
  Parameters: "-WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\launcher.ps1"" -Mode desktop"; \
  IconFilename: "{app}\icon.ico"; WorkingDir: "{app}"
Name: "{group}\Настроить OBS Virtual Camera для Discord"; Filename: "{app}\setup_discord_vcam.bat"; \
  IconFilename: "{app}\icon.ico"; WorkingDir: "{app}"
Name: "{group}\Удалить Deep-Live-Cam Studio"; Filename: "{uninstallexe}"

Name: "{autodesktop}\Deep-Live-Cam Studio"; Filename: "powershell.exe"; \
  Parameters: "-WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\launcher.ps1"" -Mode studio"; \
  IconFilename: "{app}\icon.ico"; WorkingDir: "{app}"; Tasks: desktopicon_studio
Name: "{autodesktop}\Deep-Live-Cam Classic"; Filename: "powershell.exe"; \
  Parameters: "-WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\launcher.ps1"" -Mode desktop"; \
  IconFilename: "{app}\icon.ico"; WorkingDir: "{app}"; Tasks: desktopicon_classic

[Run]
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\setup.ps1"" -InstallDir ""{app}"" -InstallOBS"; \
  WorkingDir: "{app}"; \
  StatusMsg: "Установка Python, GPU-драйвера, FFmpeg, OBS и загрузка AI-моделей (~1.9 ГБ)..."; \
  Tasks: install_obs; \
  Flags: waituntilterminated
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\setup.ps1"" -InstallDir ""{app}"""; \
  WorkingDir: "{app}"; \
  StatusMsg: "Установка Python, GPU-драйвера, FFmpeg и загрузка AI-моделей (~1.9 ГБ)..."; \
  Tasks: not install_obs; \
  Flags: waituntilterminated
Filename: "powershell.exe"; \
  Parameters: "-WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\launcher.ps1"" -Mode studio"; \
  Description: "Запустить Deep-Live-Cam Studio"; \
  WorkingDir: "{app}"; \
  Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\Deep-Live-Cam\venv"
Type: filesandordirs; Name: "{app}\Deep-Live-Cam\models"
Type: filesandordirs; Name: "{app}\backend\.workspace"
Type: files; Name: "{app}\install.log"
