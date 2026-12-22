$ErrorActionPreference = 'Stop'
$name = 'PQM Desktop Activity'
$python = Join-Path $PSScriptRoot '.venv\activity\Scripts\pythonw.exe'
$collector = Join-Path $PSScriptRoot 'activity.py'
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $python -Argument ('-X utf8 "' + $collector + '" --send') -WorkingDirectory $PSScriptRoot
$hourly = New-ScheduledTaskTrigger -Once -At (Get-Date).AddHours(1) -RepetitionInterval (New-TimeSpan -Hours 1)
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger @($hourly, $logon) -Settings $settings -Principal $principal -Force | Out-Null
Write-Output "Scheduled $name at sign-in and hourly."
