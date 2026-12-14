@echo off
setlocal
rem Clean shutdown of the whole dashboard stack. ALWAYS use this instead of
rem closing the minimized console windows: closing a window sends Ctrl+C to the
rem process, and the API can die as a "zombie" (alive but not listening), which
rem makes the next start say "worker already open" / "API unavailable".

echo Stopping dashboard web (ALL vite preview instances - they drift ports)...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":5173 :5174 :5175" ^| findstr LISTENING') do taskkill /PID %%P /F >nul 2>&1
powershell -NoProfile -Command "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*vite preview*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1

echo Stopping API (port 8000)...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr :8000 ^| findstr LISTENING') do taskkill /PID %%P /F >nul 2>&1
rem A zombie API (alive but no longer listening: uvicorn's default Windows event
rem loop closes the listening socket on WinError 64, "Accept failed on a socket"
rem in api.log) is invisible to the port lookup above, so it survived this script
rem and piled up across restarts. Kill by command line too, like the workers below
rem (own query process excluded via $PID).
powershell -NoProfile -Command "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessId -ne $PID -and $_.Name -like 'py*.exe' -and $_.CommandLine -like '*uvicorn api.main:app*--port 8000*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1

echo Stopping background workers...
rem wmic was removed from Windows 11 24H2+; use PowerShell instead. The own
rem query process (whose command line also contains the module name) is
rem excluded via $PID so the script never kills itself.
for %%M in ("services.operational_worker" "services.ict.alert_worker_supervisor" "services.ict.alert_worker" "services.ict.ai_reviewer" "jobs.calendar_refresh" "jobs.forensic_reconcile" "tools\api_watchdog.py") do (
  powershell -NoProfile -Command "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -like \"*%%~M*\" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
)

echo.
echo All processes stopped. Start again with run_dashboard.bat
pause
