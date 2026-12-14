# Registers the MT5Dash-APIWatchdog scheduled task (supervision for the
# zombie-API watchdog itself): starts at logon, restarts on failure.
# Re-running replaces the task (-Force). Uninstall: Unregister-ScheduledTask.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$action = New-ScheduledTaskAction -Execute 'py' `
    -Argument '-3.14 -u tools\api_watchdog.py --port 8000 --log-file logs\api_watchdog.log' `
    -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'MT5Dash-APIWatchdog' -Action $action `
    -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Host "Installed MT5Dash-APIWatchdog (root: $root)"
