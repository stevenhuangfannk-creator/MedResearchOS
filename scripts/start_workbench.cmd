@echo off
setlocal
set "ROOT=%~dp0..\"
set "WORKBENCH_DIR=%ROOT%workbench"
set "URL=http://127.0.0.1:5173/"

if exist "%ROOT%.venv\Scripts\python.exe" (
  call :listening 8765
  if errorlevel 1 start "MedResearchOS researchd" /min /d "%ROOT%" "%ROOT%.venv\Scripts\python.exe" -X utf8 -m researchos.cli serve
)

if not exist "%WORKBENCH_DIR%\node_modules" (
  echo [MedResearchOS] Installing workbench dependencies for first launch...
  pushd "%WORKBENCH_DIR%"
  call npm.cmd install --no-audit --no-fund
  popd
)

call :listening 5173
if errorlevel 1 start "MedResearchOS Workbench" /min /d "%WORKBENCH_DIR%" cmd /c "npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort"

powershell -NoProfile -Command "$end=(Get-Date).AddSeconds(45); do { try { $v=Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 '%URL%'; if($v.StatusCode -eq 200){ exit 0 } } catch {}; Start-Sleep -Milliseconds 500 } while((Get-Date) -lt $end); exit 1"
start "" "%URL%"
exit /b 0

:listening
powershell -NoProfile -Command "try { $c=[Net.Sockets.TcpClient]::new('127.0.0.1',%1); $c.Dispose(); exit 0 } catch { exit 1 }" >nul 2>&1
exit /b %errorlevel%
