@echo off
REM Register the EdgeFinder worker supervisor (every 5 minutes).
REM Run once as administrator. Re-running replaces the task.
setlocal
cd /d "%~dp0\.."
schtasks /Create /TN "EdgeFinderWorkerSupervisor" /TR "py \"%CD%\scripts\ensure_edgefinder_worker.py\"" /SC MINUTE /MO 5 /F
if errorlevel 1 (
  echo FAILED to register the task. Run this file as administrator.
  exit /b 1
)
echo Supervisor registered: every 5 minutes.
schtasks /Query /TN "EdgeFinderWorkerSupervisor"
