@echo off
setlocal
rem Clean shutdown of the whole dashboard stack. ALWAYS use this instead of
rem closing the minimized console windows: closing a window sends Ctrl+C to the
rem process, and the API can die as a "zombie" (alive but not listening), which
rem makes the next start say "worker already open" / "API unavailable".

echo Stopping dashboard web...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr :5173 ^| findstr LISTENING') do taskkill /PID %%P /F >nul 2>&1

echo Stopping API (port 8000)...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr :8000 ^| findstr LISTENING') do taskkill /PID %%P /F >nul 2>&1

echo Stopping background workers...
for %%M in ("services.operational_worker" "services.ict.alert_worker" "services.ict.ai_reviewer" "jobs.calendar_refresh") do (
  for /f "tokens=2 delims=," %%I in ('wmic process where "CommandLine like %%~M%%" get ProcessId /format:csv 2^>nul ^| findstr /r "[0-9]"') do taskkill /PID %%I /F >nul 2>&1
)

echo.
echo All processes stopped. Start again with run_dashboard.bat
pause
