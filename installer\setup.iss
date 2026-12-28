; Inno Setup 6+ 脚本：把 dist/voice_type/ 打成 Windows 安装包。
; 两种模式（ISCC 宏 LIGHT，由 build.ps1 -Light 控制）：
;   默认（不传 /DLIGHT）：含大模型（随安装包分发，装完即用）。内网 server 装机免首启下载。
;   -Light（/DLIGHT）：轻量安装包，只含程序（约59MB），大模型首次使用时从模型服务器下载。
; 编译：iscc installer\setup.iss   （由 build.ps1 一键调用）
; 输出：installer\output\vt-Setup-<版本>.exe
;
; 目录布局（装完后 {app}\）：
;   voice_type.exe           —— PyInstaller 产物
;   _internal\               —— Python 运行时（不动）
;   资源文件\app_ico.ico      —— 图标（四场景唯一权威来源，遵循图标规则）
;   models\                  —— 大模型（默认随安装包；-Light 首启从模型服务器下载）
;   logs\                    —— 运行日志（卸载删）
;   配置文件 vt_config.json   —— 首启由程序写，卸载保留（用户配置）
; 打包后 paths.py：PC_DIR = exe 所在目录（{app}）

; 轻量模式：build.ps1 -Light 时 ISCC 传 /DLIGHT（只定义宏存在，无值）。
; 默认（不传 /DLIGHT）= 含大模型。
; 注意：ISPP 的 `#if` 对字符串 "0" 判为真（非空字符串即真），所以不能用 /DWITH_MODELS=0 传值，
; 统一用 #ifdef LIGHT / #ifndef LIGHT 判断宏是否存在，避开字符串比较坑。

#define AppName        "VT·语音输入法"
#ifndef AppVersion
  #define AppVersion   "1.0.0"
#endif
#define AppPublisher   "Voice Type"
#define AppExeName     "voice_type.exe"
#define AppSource      "..\dist\voice_type"
#define AppDirName     "VoiceType"
#define RepoRoot       ".."

[Setup]
AppId={{D3B8C1A2-5E4F-4A9B-9C1D-0E2F3A4B5C6D}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={code:GetDefaultDir}
DefaultGroupName={#AppName}
UninstallDisplayIcon={app}\{#AppExeName}
; 压缩策略：
;   含模型（默认）：onnx 模型本身已压缩，Inno 无 per-file 跳过压缩标志，lzma2/max 压缩
;   极慢且收效甚微；内网 server 部署，700MB 可接受，用 Compression=none 打包/安装都快。
;   轻量（-Light）：只含程序（59MB），用 lzma2/max 压得更小（公网 OSS 分发省流量）。
#ifdef LIGHT
Compression=lzma2/max
SolidCompression=yes
#else
Compression=none
SolidCompression=no
#endif
OutputDir=output
OutputBaseFilename=vt-Setup-{#AppVersion}
; 图标规则：安装包图标 = 资源文件\app_ico.ico（唯一权威来源）
SetupIconFile=..\资源文件\app_ico.ico
WizardStyle=modern
; 装到 %LocalAppData% 免管理员权限
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
; 显示"选择安装位置"页，用户可自选盘符（C盘用户目录/D盘/E盘等，免管理员有写权限即可）
DisableDirPage=no
CloseApplications=yes
RestartApplications=no
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible

[Languages]
Name: "zh"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
; 桌面快捷方式默认勾选（去掉 Flags: unchecked，安装时默认建立桌面图标）
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加选项:"

[Files]
; --- PyInstaller 产物：voice_type.exe + _internal\ + 资源文件\ ---
; 程序目录不含 models\（模型在下方单独打进 {app}\models），logs\、vt_config.json 由运行期生成/保留
Source: "{#AppSource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "models\*,logs\*,vt_config.json"
; --- 图标：onedir 的 datas 在 _internal\资源文件，复制到顶层 {app}\资源文件（与 [Icons] 引用一致）---
Source: "{#AppSource}\_internal\资源文件\app_ico.ico"; DestDir: "{app}\资源文件"; Flags: ignoreversion
; --- 手机端 APK：随电脑端一起安装，供手机局域网下载（电脑 http://IP:8091/vt-phone.apk）---
Source: "..\..\phone\app\build\outputs\apk\debug\vt.apk"; DestDir: "{app}\phone"; Flags: ignoreversion
; --- 大模型：默认随安装包分发（内网 server 装机免首启下载）。
;    -Light（/DLIGHT）则不含模型，首次运行时从模型服务器（models_base_url）下载。
;    打包模型：双语ASR2026（bilingual=true 用）+ ASR中文准确版2025（ASR_DEFAULT_MODEL，无配置/非双语
;    机器默认必需）+ 标点 + 语义bge + 唤醒词。依据：本机 vt_config.json bilingual=true 用双语；
;    server 无 vt_config.json → 默认配置 bilingual=false → 需要中文准确版2025。
;    未打包模型：快速版14M(2023)、声纹(voiceprint 默认关闭)、旧双语2023、download 缓存。 ---
#ifndef LIGHT
Source: "..\models\sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-zh-en-int8-2026-06-05\*"; DestDir: "{app}\models\sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-zh-en-int8-2026-06-05"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\models\sherpa-onnx-streaming-zipformer-zh-int8-2025-06-30\*"; DestDir: "{app}\models\sherpa-onnx-streaming-zipformer-zh-int8-2025-06-30"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\models\sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12\*"; DestDir: "{app}\models\sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\models\bge-small-zh\*"; DestDir: "{app}\models\bge-small-zh"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\models\sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20\*"; DestDir: "{app}\models\sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif

[Icons]
; 图标规则：快捷方式 IconFilename 必须指向 {app}\资源文件\app_ico.ico
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\资源文件\app_ico.ico"
Name: "{commondesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\资源文件\app_ico.ico"; Tasks: desktopicon
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"

[Run]
; 安装完成自动运行（无 postinstall/skipifsilent：装完立即启动，静默也运行）
Filename: "{app}\{#AppExeName}"; Description: "立即启动 {#AppName}"; Flags: nowait

[UninstallDelete]
; 卸载删模型 + 日志（保留用户配置 vt_config.json）
Type: filesandordirs; Name: "{app}\models"
Type: filesandordirs; Name: "{app}\logs"
; 强删 _internal（运行时可能新增 __pycache__ 等）
Type: filesandordirs; Name: "{app}\_internal"

[Code]
// ---- 安装行为（2026-11-12 用户要求 + 2026-11-26 强化）----
// 1) 安装前强制关闭已在运行的 voice_type（CloseApplications=yes 检测文件占用 + 强杀兜底）
// 2) 安装时先静默卸载旧版程序（干净重装，用户要求「卸载旧的程序」）
// 3) 安装时自动删除旧版安装程序（保留正在运行的这一个，用户要求「保留最新」）

var
  PrevDir: String; // 旧版安装位置（用于新装到同一目录）
  ModelsBackup: String; // 轻量包升级时备份的旧模型目录（避免卸载器删除后重下）

procedure KillRunningApp;
var
  ResultCode: Integer;
begin
  Exec('taskkill.exe', '/IM voice_type.exe /F /T', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

// 读取旧版卸载信息（规范 §七：检查 HKLM64/HKLM32/HKCU64/HKCU32 四个注册表视图），
// 并把旧版安装目录存入 PrevDir（用于新装到同一目录）
function GetOldUninstallInfo(var UninstallString: String): Boolean;
var
  SubKey: String;
  Len: Integer;
begin
  Result := False;
  SubKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{D3B8C1A2-5E4F-4A9B-9C1D-0E2F3A4B5C6D}_is1';
  PrevDir := '';
  // 规范要求：四个视图任一命中即可
  if RegQueryStringValue(HKLM64, SubKey, 'UninstallString', UninstallString) then
    RegQueryStringValue(HKLM64, SubKey, 'InstallLocation', PrevDir)
  else if RegQueryStringValue(HKLM32, SubKey, 'UninstallString', UninstallString) then
    RegQueryStringValue(HKLM32, SubKey, 'InstallLocation', PrevDir)
  else if RegQueryStringValue(HKCU64, SubKey, 'UninstallString', UninstallString) then
    RegQueryStringValue(HKCU64, SubKey, 'InstallLocation', PrevDir)
  else if RegQueryStringValue(HKCU32, SubKey, 'UninstallString', UninstallString) then
    RegQueryStringValue(HKCU32, SubKey, 'InstallLocation', PrevDir);
  if UninstallString <> '' then
  begin
    // 去掉尾部反斜杠，避免默认目录带多余 '\'
    Len := Length(PrevDir);
    while (Len > 0) and (PrevDir[Len] = '\') do
    begin
      Delete(PrevDir, Len, 1);
      Len := Len - 1;
    end;
    Result := True;
  end;
end;

#ifdef LIGHT
// 轻量包（不含模型）升级时备份旧版 models 目录：
// 重命名 {app}\models -> {app}\models_old，卸载器 [UninstallDelete] 只认 {app}\models，
// 改名后卸载不会删除备份，安装完成后由 RestoreModels 还原到新装位置（避免用户重下大模型）。
// 含模型包（默认）不需要：卸载器删旧 models，[Files] 会写入包内新模型。
procedure BackupModels;
begin
  ModelsBackup := '';
  if PrevDir = '' then Exit;
  if DirExists(PrevDir + '\models') then
  begin
    ModelsBackup := PrevDir + '\models_old';
    if DirExists(ModelsBackup) then
      DelTree(ModelsBackup, True, True, True);
    if RenameFile(PrevDir + '\models', ModelsBackup) then
      Log('已备份旧模型目录 -> ' + ModelsBackup)
    else
    begin
      ModelsBackup := '';
      Log('备份旧模型目录失败（升级后可能需重下模型）');
    end;
  end;
end;

// 还原备份的旧模型到新装位置（新装不含模型，避免重下）。
procedure RestoreModels;
var
  NewApp: String;
begin
  if ModelsBackup = '' then Exit;
  NewApp := ExpandConstant('{app}');
  if not DirExists(NewApp + '\models') then
  begin
    if RenameFile(ModelsBackup, NewApp + '\models') then
      Log('已还原备份模型 -> ' + NewApp + '\models')
    else
      Log('还原模型失败（备份仍在 ' + ModelsBackup + '）');
  end
  else
  begin
    Log('新装位置已有 models，删除备份 ' + ModelsBackup);
    DelTree(ModelsBackup, True, True, True);
  end;
  ModelsBackup := '';
end;
#endif

function InitializeSetup(): Boolean;
var
  UninstallString: String;
  ResultCode: Integer;
begin
  PrevDir := '';
  ModelsBackup := '';
  KillRunningApp;
  // 用户要求：安装时先静默卸载旧版程序（干净重装）
  if GetOldUninstallInfo(UninstallString) then
  begin
#ifdef LIGHT
    // 轻量包：升级前备份旧 {app}\models（卸载器会删它）
    BackupModels;
#endif
    Log('检测到旧版安装，静默卸载: ' + UninstallString);
    UninstallString := RemoveQuotes(UninstallString);
    // 规范 §七 卸载参数：/SILENT /NORESTART /SUPPRESSMSGBOXES
    if Exec(UninstallString, '/SILENT /NORESTART /SUPPRESSMSGBOXES', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
      Log('旧版卸载完成，结果码=' + IntToStr(ResultCode))
    else
      Log('旧版卸载执行失败: ' + UninstallString);
  end;
  Result := True;
end;

// 新装默认目录 = 旧版目录（若存在，保证重装到同一位置），否则 %LocalAppData%\VoiceType
function GetDefaultDir(Param: String): String;
begin
  if PrevDir <> '' then
    Result := PrevDir
  else
    Result := ExpandConstant('{localappdata}\{#AppDirName}');
end;

procedure DeleteOldSetupsInDir(const Dir: String; const CurName: String; const Depth: Integer);
var
  FindRec: TFindRec;
  F: String;
begin
  try
    if FindFirst(Dir + 'vt-Setup-*.exe', FindRec) then
    begin
      try
        repeat
          if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0 then
          begin
            F := Dir + FindRec.Name;
            if CompareText(FindRec.Name, CurName) <> 0 then
            begin
              if DeleteFile(F) then
                Log('已删除旧安装程序: ' + F);
            end;
          end;
        until not FindNext(FindRec);
      finally
        FindClose(FindRec);
      end;
    end;
    // 递归子目录（仅桌面类目录用，Depth 上限防扫描过深）
    if Depth > 0 then
    begin
      if FindFirst(Dir + '*', FindRec) then
      begin
        try
          repeat
            if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
            begin
              if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
                DeleteOldSetupsInDir(Dir + FindRec.Name + '\', CurName, Depth - 1);
            end;
          until not FindNext(FindRec);
        finally
          FindClose(FindRec);
        end;
      end;
    end;
  except
    Log('DeleteOldSetups 目录异常: ' + Dir);
  end;
end;

procedure DeleteOldSetups;
var
  Roots: array of String;
  I: Integer;
  CurName: String;
begin
  CurName := ExtractFileName(ExpandConstant('{srcexe}'));
  // 2026-11-26 用户要求「删除旧安装包保留最新」：扩展扫描位置，
  // 原来只扫 3 处（安装包目录/Downloads/用户桌面）漏掉公共桌面/temp/D盘 → server 积了 5 个安装包。
  SetArrayLength(Roots, 8);
  Roots[0] := ExtractFilePath(ExpandConstant('{srcexe}'));
  Roots[1] := GetEnv('USERPROFILE') + '\Downloads\';
  Roots[2] := ExpandConstant('{userdesktop}') + '\';
  Roots[3] := ExpandConstant('{commondesktop}') + '\';
  Roots[4] := GetEnv('USERPROFILE') + '\Desktop\';
  Roots[5] := 'C:\temp\vt_setup\';
  Roots[6] := 'D:\';
  Roots[7] := GetEnv('PUBLIC') + '\Desktop\';
  for I := 0 to GetArrayLength(Roots) - 1 do
  begin
    // 桌面类目录递归 1 层（含「股票程序安装」等子目录），其余只扫本级
    if (I = 2) or (I = 3) or (I = 4) or (I = 7) then
      DeleteOldSetupsInDir(Roots[I], CurName, 1)
    else
      DeleteOldSetupsInDir(Roots[I], CurName, 0);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  DeleteOldSetups;
  Result := '';
end;

// 卸载时清掉「开机启动」启动项（2026-12-21）：该值由程序运行时写在
// HKCU\Software\Microsoft\Windows\CurrentVersion\Run（值名 VTVoiceType，
// 见 vt/autostart.py），Inno 不会自动删除，这里在卸载开始时兜底清掉。
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    if RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'VTVoiceType') then
      Log('已删除开机启动项 VTVoiceType');
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
#ifdef LIGHT
  // 轻量包（不含模型）：文件复制完成后，把升级前备份的旧模型还原到新装位置（避免重下）
  if CurStep = ssPostInstall then
    RestoreModels;
#endif
end;
