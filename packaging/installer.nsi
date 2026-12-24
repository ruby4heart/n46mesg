; Installer for the current Windows user, no administrator rights needed.
; makensis -INPUTCHARSET UTF8 -DVERSION=<x.y.z> -DSOURCE=<dist\sakamichimsg> -DOUTPUT=<setup.exe> installer.nsi

Unicode true
ManifestDPIAware true
RequestExecutionLevel user
SetCompressor /SOLID lzma

!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "Sections.nsh"
!include "WordFunc.nsh"

!define APP "sakamichimsg"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP}"
; autostart.py reads and changes the same entry.
!define RUN_KEY "Software\Microsoft\Windows\CurrentVersion\Run"
; Used before version 1.3 and by install-startup-task.ps1.
!define STARTUP_LINK "$SMSTARTUP\sakamichimsg-background-watcher.lnk"

Name "${APP}"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\${APP}"
InstallDirRegKey HKCU "${UNINSTALL_KEY}" "InstallLocation"
SetFont /LANG=2052 "Microsoft YaHei UI" 9
BrandingText "粉丝自制的非官方软件"

VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=2052 "ProductName" "${APP}"
VIAddVersionKey /LANG=2052 "FileDescription" "${APP} 安装程序"
VIAddVersionKey /LANG=2052 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=2052 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=2052 "LegalCopyright" ""

!define MUI_ICON "..\assets\icon\sakamichimsg.ico"
!define MUI_UNICON "..\assets\icon\sakamichimsg.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "installer-side.bmp"
!define MUI_WELCOMEPAGE_TITLE "把每一条消息，留在自己身边"
!define MUI_WELCOMEPAGE_TEXT "将安装 ${APP} ${VERSION}。$\r$\n$\r$\n它会把你在乃木坂46、日向坂46 Message 里订阅的消息、照片、视频和语音保存到这台电脑，方便随时翻看。$\r$\n$\r$\n这是粉丝自制的非官方软件，与两个团体及其运营方无关。"
!define MUI_COMPONENTSPAGE_NODESC
!define MUI_FINISHPAGE_TITLE "安装完成"
!define MUI_FINISHPAGE_TEXT "可以从桌面或开始菜单打开 ${APP}。$\r$\n$\r$\n关闭窗口后它会留在右下角托盘里继续接收消息，右键托盘图标可以退出。是否开机自动接收，随时可以在“设置 → 接收消息”里更改。"
!define MUI_FINISHPAGE_RUN "$INSTDIR\${APP}.exe"
!define MUI_FINISHPAGE_RUN_TEXT "现在打开"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

; A running program keeps its own file locked against writing.
!macro WAIT_UNTIL_CLOSED
  ${Do}
    ${IfNot} ${FileExists} "$INSTDIR\${APP}.exe"
      ${ExitDo}
    ${EndIf}
    ClearErrors
    FileOpen $0 "$INSTDIR\${APP}.exe" a
    ${IfNot} ${Errors}
      FileClose $0
      ${ExitDo}
    ${EndIf}
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${APP} 正在运行。$\r$\n请先右键右下角的托盘图标，选择“退出”，然后点“重试”。" /SD IDCANCEL IDRETRY +2
    Abort
  ${Loop}
!macroend

Section "${APP}（必需）" SectionProgram
  SectionIn RO
  !insertmacro WAIT_UNTIL_CLOSED
  SetOutPath "$INSTDIR"
  ; Files of an older version must not mix with the new ones.
  RMDir /r "$INSTDIR\_internal"
  File /r "${SOURCE}\*.*"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  CreateShortCut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\${APP}.exe"

  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\${APP}.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "${APP}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "EstimatedSize" "$0"
SectionEnd

Section "桌面快捷方式" SectionDesktop
  CreateShortCut "$DESKTOP\${APP}.lnk" "$INSTDIR\${APP}.exe"
SectionEnd

Section "开机后自动在后台接收消息" SectionStartup
  WriteRegStr HKCU "${RUN_KEY}" "${APP}" '"$INSTDIR\${APP}.exe" --minimized'
  Delete "${STARTUP_LINK}"
SectionEnd

Section "-WithoutStartup"
  ${IfNot} ${SectionIsSelected} ${SectionStartup}
    DeleteRegValue HKCU "${RUN_KEY}" "${APP}"
    Delete "${STARTUP_LINK}"
  ${EndIf}
SectionEnd

Function .onInit
  ; An update keeps what was chosen before.
  ReadRegStr $0 HKCU "${UNINSTALL_KEY}" "DisplayVersion"
  ${If} $0 != ""
    ReadRegStr $1 HKCU "${RUN_KEY}" "${APP}"
    ; Versions before 1.3 left it switched off without asking.
    ${VersionCompare} "$0" "1.3.0" $2
    ${If} $1 == ""
    ${AndIf} $2 != 2
      !insertmacro UnselectSection ${SectionStartup}
    ${EndIf}
  ${EndIf}
  ${If} $0 != ""
  ${AndIfNot} ${FileExists} "$DESKTOP\${APP}.lnk"
    !insertmacro UnselectSection ${SectionDesktop}
  ${EndIf}
FunctionEnd

Section "Uninstall"
  !insertmacro WAIT_UNTIL_CLOSED
  Delete "$DESKTOP\${APP}.lnk"
  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "${STARTUP_LINK}"
  DeleteRegValue HKCU "${RUN_KEY}" "${APP}"
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\${APP}.exe"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\config.local.example.json"
  Delete "$INSTDIR\uninstall.exe"
  ; Only removes the directory when nothing of the user's is in it.
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  ; The speech recognition is large and can be downloaded again at any time.
  RMDir /r "$LOCALAPPDATA\${APP}\speech"
  ; "folder" in the outermost level of this note is a place the user chose.
  StrCpy $R1 ""
  ClearErrors
  FileOpen $R0 "$LOCALAPPDATA\${APP}\location.json" r
  ${IfNot} ${Errors}
    ${Do}
      FileRead $R0 $R2
      ${If} ${Errors}
        ${ExitDo}
      ${EndIf}
      StrCpy $R2 $R2 11
      ${If} $R2 == '  "folder":'
        StrCpy $R1 "chosen"
      ${EndIf}
    ${Loop}
    FileClose $R0
  ${EndIf}
  ${If} $R1 != ""
    MessageBox MB_OK|MB_ICONINFORMATION "程序已卸载。$\r$\n$\r$\n保存的消息、照片和设置还留在你自己选的那个文件夹里（名字是 ${APP}）。$\r$\n$\r$\n不再需要时可以手动删除它。以后重新安装，会接着用那里的数据。" /SD IDOK
  ${ElseIf} ${FileExists} "$LOCALAPPDATA\${APP}\*.*"
    MessageBox MB_OK|MB_ICONINFORMATION "程序已卸载。$\r$\n$\r$\n保存的消息、照片和设置还留在：$\r$\n$LOCALAPPDATA\${APP}$\r$\n$\r$\n不再需要时可以手动删除这个文件夹。" /SD IDOK
  ${EndIf}
SectionEnd
