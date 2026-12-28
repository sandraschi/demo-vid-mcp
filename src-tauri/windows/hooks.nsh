; Fleet Tauri: kill UI + backend before install/uninstall (backend locks resources/*.exe).
; Client registration: mcp-clients.nsh (vendored fleet canonical) registers the
; stdio backend in detected AI tools when the user agrees. /NOMCP skips it.
!define MCP_REG_NAME "demo-vid-mcp"
!define MCP_REG_EXE "demo-vid-mcp-backend.exe"
!include "${__FILEDIR__}\mcp-clients.nsh"
!macro KillFleetSidecars
  DetailPrint "Stopping fleet processes..."
  ExecWait 'taskkill /F /IM demo-vid-mcp-backend.exe /T' $0
  ExecWait 'taskkill /F /IM demo-vid-mcp-native.exe /T' $0
  !if "${INSTALLMODE}" == "currentUser"
    nsis_tauri_utils::KillProcessCurrentUser "demo-vid-mcp-backend.exe"
    Pop $0
    nsis_tauri_utils::KillProcessCurrentUser "demo-vid-mcp-native.exe"
    Pop $0
  !else
    nsis_tauri_utils::KillProcess "demo-vid-mcp-backend.exe"
    Pop $0
    nsis_tauri_utils::KillProcess "demo-vid-mcp-native.exe"
    Pop $0
  !endif
  Sleep 2000
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro KillFleetSidecars
  ; An old backend beside the app must not survive; the current one lives in resources\.
  Delete "$INSTDIR\demo-vid-mcp-backend.exe"
!macroend

!macro NSIS_HOOK_POSTINSTALL
  !insertmacro McpClientsRegister
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro KillFleetSidecars
  !insertmacro McpClientsUnregister
!macroend
