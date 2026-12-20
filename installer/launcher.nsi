Unicode true
RequestExecutionLevel user
SilentInstall silent
Name "F.K.A.E"
Icon "${ROOT}\assets\fkae.ico"
OutFile "${WORK}\FKAE.exe"
VIProductVersion "1.0.0.0"
VIAddVersionKey "ProductName" "F.K.A.E"
VIAddVersionKey "FileDescription" "F.K.A.E"
VIAddVersionKey "FileVersion" "1.0.0"
VIAddVersionKey "LegalCopyright" "F.K.A.E"
Section
    SetOutPath "$EXEDIR"
    IfFileExists "$EXEDIR\windows_start.py" 0 failed
    IfFileExists "$EXEDIR\runtime\python313.dll" 0 failed
    Exec '"$EXEDIR\runtime\pythonw.exe" -B "$EXEDIR\windows_start.py"'
    IfErrors failed
    Quit
    failed:
    MessageBox MB_ICONSTOP "Не удалось открыть F.K.A.E. Повторите установку с помощью FKAE-Setup.exe."
    SetErrorLevel 1
SectionEnd
