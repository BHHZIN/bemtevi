Unicode True
RequestExecutionLevel user
!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"

Name "bemtevi ${VERSION}"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\bemtevi"
SetCompressor /SOLID lzma
SetCompressorDictSize 32
BrandingText "bemtevi  ·  ${VERSION}"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\bemtevi"
!define MUI_ICON "${APP}\bemtevi.ico"
!define MUI_UNICON "${APP}\bemtevi.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Instalar o bemtevi"
!define MUI_WELCOMEPAGE_TEXT "Use o bemtevi no Windows com Hermes, OpenCode ou Claude Code.$\r$\n$\r$\nO aplicativo, o Python e o núcleo nativo serão instalados só para você. A instalação funciona sem internet e não altera o PATH.$\r$\n$\r$\nVocê poderá escolher as integrações e o modelo ao configurar o aplicativo. Voz e modelos locais são opcionais e precisam de componentes adicionais."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\app\bemteviw.exe"
!define MUI_FINISHPAGE_RUN_PARAMETERS "onboard"
!define MUI_FINISHPAGE_RUN_TEXT "Configurar o bemtevi"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "PortugueseBR"
Var Portable

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "O bemtevi requer o Windows de 64 bits." /SD IDOK
    Abort
  ${EndIf}
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/PORTABLE" $1
  ${IfNot} ${Errors}
    StrCpy $Portable "1"
  ${EndIf}
FunctionEnd

Section "bemtevi"
  SetShellVarContext current
  ${If} $Portable != "1"
    ReadRegStr $0 HKCU "${KEY}" "InstallLocation"
    StrCmp $0 "" 0 occupied
  ${EndIf}
  IfFileExists "$INSTDIR\app\*.*" occupied 0
  IfFileExists "$INSTDIR\Uninstall.exe" occupied 0
  ClearErrors
  SetOutPath "$INSTDIR\app"
  File /r "${APP}\*"
  IfErrors failed
  ; Populate only the bundled interpreter's local cache. No server, user
  ; profile, microphone, network connection or desktop is needed for imports.
  DetailPrint "Preparando o servidor MCP para o primeiro uso..."
  nsExec::Exec /TIMEOUT=90000 '"$INSTDIR\app\python.exe" -I -c "import bemtevi.cli, bemtevi.mcp_server, mcp.server.mcpserver"'
  Pop $1
  ${If} $1 != "0"
    DetailPrint "O cache do MCP será preparado no primeiro uso."
  ${EndIf}
  ClearErrors
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  IfErrors failed
  ${If} $Portable == "1"
    FileOpen $0 "$INSTDIR\app\bemtevi-portable.txt" w
    FileWrite $0 "portable"
    FileClose $0
  ${Else}
    CreateDirectory "$SMPROGRAMS\bemtevi"
    CreateShortCut "$SMPROGRAMS\bemtevi\bemtevi.lnk" "$INSTDIR\app\bemteviw.exe" "popup --show --expanded" "$INSTDIR\app\bemtevi.ico"
    CreateShortCut "$SMPROGRAMS\bemtevi\ChatGPT via Codex.lnk" "$INSTDIR\app\bemteviw.exe" "popup --show --expanded --engine codex" "$INSTDIR\app\bemtevi.ico"
    CreateShortCut "$SMPROGRAMS\bemtevi\Claude Code via MCP.lnk" "$INSTDIR\app\bemteviw.exe" "popup --show --expanded --engine claude-code" "$INSTDIR\app\bemtevi.ico"
    CreateShortCut "$SMPROGRAMS\bemtevi\Configurar.lnk" "$INSTDIR\app\bemteviw.exe" "onboard" "$INSTDIR\app\bemtevi.ico"
    CreateShortCut "$SMPROGRAMS\bemtevi\Histórico.lnk" "$INSTDIR\app\bemteviw.exe" "console" "$INSTDIR\app\bemtevi.ico"
    WriteRegStr HKCU "${KEY}" "DisplayName" "bemtevi"
    WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\app\bemtevi.ico"
    WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
    WriteRegStr HKCU "${KEY}" "Publisher" "Bruno Henrique (BHHZIN)"
    WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${KEY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
    WriteRegDWORD HKCU "${KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
  ${EndIf}
  Goto done
occupied:
  MessageBox MB_ICONSTOP|MB_OK "Já existe uma instalação ou a pasta está ocupada. Feche o bemtevi e use o desinstalador anterior antes de instalar novamente. O histórico e as configurações ficam fora da pasta do aplicativo." /SD IDOK
  SetErrorLevel 2
  Abort
failed:
  MessageBox MB_ICONSTOP|MB_OK "Não foi possível concluir a instalação. Confira o espaço disponível e as permissões da pasta." /SD IDOK
  SetErrorLevel 3
  Abort
done:
SectionEnd

!macro CheckUnlocked Path
  ${If} ${FileExists} "${Path}"
    ClearErrors
    FileOpen $1 "${Path}" a
    IfErrors busy
    FileClose $1
  ${EndIf}
!macroend

Section "Uninstall"
  SetShellVarContext current
  IfFileExists "$INSTDIR\app\bemtevi-runtime.txt" 0 invalid
  IfFileExists "$INSTDIR\app\bemtevi-portable.txt" files 0
  ReadRegStr $0 HKCU "${KEY}" "InstallLocation"
  StrCmp $0 "$INSTDIR" 0 invalid
files:
  SetOutPath "$TEMP"
  !include "${LOCKS}"
  !include "${CLEANUP}"
  IfFileExists "$INSTDIR\app\bemtevi-portable.txt" finish 0
  Delete "$SMPROGRAMS\bemtevi\bemtevi.lnk"
  Delete "$SMPROGRAMS\bemtevi\ChatGPT via Codex.lnk"
  Delete "$SMPROGRAMS\bemtevi\Claude Code via MCP.lnk"
  Delete "$SMPROGRAMS\bemtevi\Configurar.lnk"
  Delete "$SMPROGRAMS\bemtevi\Histórico.lnk"
  RMDir "$SMPROGRAMS\bemtevi"
  DeleteRegKey HKCU "${KEY}"
finish:
  Delete "$INSTDIR\app\bemtevi-portable.txt"
  Delete "$INSTDIR\app\bemtevi-runtime.txt"
  RMDir "$INSTDIR\app"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  Goto done
busy:
  MessageBox MB_ICONSTOP|MB_OK "Um arquivo está em uso. Feche o bemtevi e os clientes MCP e tente desinstalar novamente." /SD IDOK
  SetErrorLevel 4
  Abort
invalid:
  MessageBox MB_ICONSTOP|MB_OK "Não encontrei a instalação correspondente. Nenhum arquivo foi removido." /SD IDOK
  SetErrorLevel 2
  Abort
done:
SectionEnd
