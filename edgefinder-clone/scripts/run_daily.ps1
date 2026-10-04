# Daily persistence job — register with Windows Task Scheduler (run once, admin not required):
#
#   powershell -ExecutionPolicy Bypass -File scripts\run_daily.ps1
#   # one-time registration (adjust paths), from an elevated PowerShell:
#   $action  = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-ExecutionPolicy Bypass -File C:\path\to\edgefinder-clone\scripts\run_daily.ps1"
#   $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 06:00
#   Register-ScheduledTask -TaskName "EdgeFinder persist_daily" -Action $action -Trigger $trigger
#
# The wrapper runs the job with the same interpreter used during development.
$ErrorActionPreference = "Continue"
Set-Location -Path (Join-Path $PSScriptRoot "..")
python -m jobs.persist_daily *>> (Join-Path (Get-Location) "data\store\job_log.txt")
