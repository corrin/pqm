$ErrorActionPreference = 'Stop'
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$login = New-ScheduledTaskTrigger -AtLogOn -User $user
$hourly = New-ScheduledTaskTrigger -Once -At (Get-Date).AddHours(1) -RepetitionInterval (New-TimeSpan -Hours 1)
$morning = New-ScheduledTaskTrigger -Daily -At '05:20'
$python = Join-Path $PSScriptRoot '.venv\activity\Scripts\pythonw.exe'
foreach ($script in 'foreground','collector') {
    $name = "PQM $script"
    $path = Join-Path $PSScriptRoot "$script.py"
    $action = New-ScheduledTaskAction -Execute $python -Argument ('-X utf8 "' + $path + '"') -WorkingDirectory $PSScriptRoot
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5) -ExecutionTimeLimit ([TimeSpan]::Zero)
    $triggers = @($login)
    if ($script -eq 'collector') {
        $triggers += @($hourly,$morning)
        $settings.ExecutionTimeLimit = 'PT30M'
    }
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings -Principal $principal -Force | Out-Null
    Start-ScheduledTask -TaskName $name
}
