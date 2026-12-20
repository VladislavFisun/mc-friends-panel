Unicode true
RequestExecutionLevel user
!include "MUI2.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
!define APPKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\FKAE"
Name "F.K.A.E"
OutFile "${WORK}\FKAE-Setup.exe"
InstallDir "$LOCALAPPDATA\FKAE"
InstallDirRegKey HKCU "${APPKEY}" "InstallLocation"
SetCompressor /SOLID lzma
SetCompressorDictSize 16
SetDatablockOptimize on
BrandingText "F.K.A.E   /   Minecraft Java"
VIProductVersion "1.0.0.0"
VIAddVersionKey "ProductName" "F.K.A.E"
VIAddVersionKey "FileDescription" "Установка F.K.A.E"
VIAddVersionKey "FileVersion" "1.0.0"
VIAddVersionKey "LegalCopyright" "F.K.A.E"
!define MUI_ICON "${ROOT}\assets\fkae.ico"
!define MUI_UNICON "${ROOT}\assets\fkae.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Установка F.K.A.E"
!define MUI_WELCOMEPAGE_TEXT "Панель для игры в Minecraft Java с друзьями.$\r$\n$\r$\nУстановщик добавит приложение в меню «Пуск». Python и библиотеки интерфейса уже включены.$\r$\n$\r$\nПри первом запуске потребуется интернет для загрузки Java и компонентов сервера."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\FKAE.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Открыть F.K.A.E"
!define MUI_FINISHPAGE_SHOWREADME
!define MUI_FINISHPAGE_SHOWREADME_TEXT "Создать ярлык на рабочем столе"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION DesktopLink
!define MUI_FINISHPAGE_TEXT "Панель установлена. Для первого запуска откройте F.K.A.E и следуйте подсказкам. Игровые компоненты загружаются один раз."
!insertmacro MUI_PAGE_FINISH
!define MUI_UNCONFIRMPAGE_TEXT_TOP "Приложение и ярлыки будут удалены. Миры, сборки, резервные копии и настройки останутся в папке установки."
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH
!insertmacro MUI_LANGUAGE "Russian"

!macro EnsureClosed
    System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\FKAE.Desktop") p.r0'
    ${If} $0 != 0
        System::Call 'kernel32::CloseHandle(p r0)'
        MessageBox MB_ICONSTOP "Перед продолжением остановите сервер и закройте F.K.A.E." /SD IDOK
        Abort
    ${EndIf}
!macroend

Function .onInit
    ${IfNot} ${RunningX64}
    ${OrIfNot} ${AtLeastWin10}
        MessageBox MB_ICONSTOP "Требуется Windows 10 или новее, 64-разрядная версия." /SD IDOK
        Abort
    ${EndIf}
    !insertmacro EnsureClosed
FunctionEnd

Function DesktopLink
    SetOutPath "$INSTDIR"
    CreateShortcut "$DESKTOP\F.K.A.E — Панель.lnk" "$INSTDIR\FKAE.exe"
FunctionEnd

Section
    !insertmacro EnsureClosed
    ReadRegStr $0 HKCU "${APPKEY}" "InstallLocation"
    ${If} $0 != ""
    ${AndIf} $0 != $INSTDIR
        MessageBox MB_ICONSTOP "Для обновления выберите установленную папку $0." /SD IDOK
        Abort
    ${EndIf}
    ${If} ${FileExists} "$INSTDIR\*.*"
    ${AndIfNot} ${FileExists} "$INSTDIR\.fkae-install"
        MessageBox MB_ICONSTOP "Выберите пустую папку или папку предыдущей EXE-установки F.K.A.E." /SD IDOK
        Abort
    ${EndIf}
    SetOutPath "$INSTDIR"
    FileOpen $0 "$INSTDIR\.fkae-install" w
    FileWrite $0 "FKAE Windows"
    FileClose $0
    !include "${WORK}\payload.nsh"
    SetOutPath "$INSTDIR"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    WriteRegStr HKCU "${APPKEY}" "DisplayName" "F.K.A.E"
    WriteRegStr HKCU "${APPKEY}" "DisplayVersion" "1.0.0"
    WriteRegStr HKCU "${APPKEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${APPKEY}" "DisplayIcon" "$INSTDIR\FKAE.exe"
    WriteRegStr HKCU "${APPKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegDWORD HKCU "${APPKEY}" "NoModify" 1
    WriteRegDWORD HKCU "${APPKEY}" "NoRepair" 1
    CreateShortcut "$SMPROGRAMS\F.K.A.E — Панель.lnk" "$INSTDIR\FKAE.exe"
    IfSilent 0 +2
    Call DesktopLink
SectionEnd

Function un.onInit
    !insertmacro EnsureClosed
    ReadRegStr $0 HKCU "${APPKEY}" "InstallLocation"
    ${If} $0 != $INSTDIR
    ${OrIfNot} ${FileExists} "$INSTDIR\.fkae-install"
        Abort
    ${EndIf}
FunctionEnd

Section "Uninstall"
    !insertmacro EnsureClosed
    Delete "$SMPROGRAMS\F.K.A.E — Панель.lnk"
    Delete "$DESKTOP\F.K.A.E — Панель.lnk"
    DeleteRegKey HKCU "${APPKEY}"
    !include "${WORK}\remove.nsh"
    Delete "$INSTDIR\Uninstall.exe"
    ; Leave the marker if there is user data so reinstallation can rediscover it.
    Delete "$INSTDIR\.fkae-install"
    RMDir "$INSTDIR"
    IfFileExists "$INSTDIR\*.*" 0 done
    FileOpen $0 "$INSTDIR\.fkae-install" w
    FileWrite $0 "FKAE Windows"
    FileClose $0
    done:
SectionEnd
