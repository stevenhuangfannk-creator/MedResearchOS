@echo off
setlocal
chcp 65001 >nul

set "WORKBENCH_DIR=%~dp0..\workbench"
set "URL=http://127.0.0.1:5173/"

if not exist "%WORKBENCH_DIR%\node_modules" (
  echo [MedResearchOS] Installing workbench dependencies for first launch...
  pushd "%WORKBENCH_DIR%"
  call npm install --no-audit --no-fund
  popd
)

powershell -NoProfile -Command "try { $c = New-Object System.Net.Sockets.TcpClient('127.0.0.1', 5173); $c.Close(); exit 0 } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 (
  echo MedResearchOS Workbench is already running on %URL%
  start "" "%URL%"
  exit /b 0
)

echo Starting MedResearchOS Workbench server...
start "MedResearchOS Workbench" /D "%WORKBENCH_DIR%" cmd /k "npm run dev -- --host 127.0.0.1 --port 5173"

for /L %%i in (1,1,15) do (
  powershell -NoProfile -Command "try { $c = New-Object System.Net.Sockets.TcpClient('127.0.0.1', 5173); $c.Close(); exit 0 } catch { exit 1 }" >nul 2>&1
  if not errorlevel 1 goto :open_browser
  timeout /t 1 /nobreak >nul
)

echo Timed out waiting for port 5173, opening browser anyway...
:open_browser
start "" "%URL%"
endlocal
