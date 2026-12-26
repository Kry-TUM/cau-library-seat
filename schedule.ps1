param(
    [ValidateSet('status','enable','disable','check')]
    [string]$Mode,
    [string]$Python
)
$ErrorActionPreference = 'Stop'
$name = 'CAU-Library-Seat-0700'
$script = Join-Path $PSScriptRoot 'reserve.py'
$existing = Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction SilentlyContinue
if ($existing -and $Mode -ne 'check' -and
    ($existing.Actions.Count -ne 1 -or $existing.Actions[0].WorkingDirectory -ne $PSScriptRoot)) {
    throw 'This task belongs to a different installation.'
}
if ($Mode -eq 'status') {
    if ($existing) { Write-Output $existing.State } else { Write-Output 'Off' }
    exit
}
if ($Mode -eq 'disable') {
    if ($existing) {
        Unregister-ScheduledTask -TaskName $name -TaskPath '\' -Confirm:$false
    }
    exit
}
if ([TimeZoneInfo]::Local.BaseUtcOffset.TotalHours -ne 8) {
    throw 'Windows timezone must be UTC+8.'
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Python not found' }
$action = New-ScheduledTaskAction -Execute $Python -Argument ('-X utf8 "' + $script + '" --scheduled') -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.AddHours(7).AddMinutes(1))
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Minutes 7) -MultipleInstances IgnoreNew
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$task = New-ScheduledTask -Action $action -Trigger $trigger -Settings $settings -Principal $principal
if ($Mode -eq 'check') {
    Write-Output $task.Triggers[0].StartBoundary
    Write-Output $task.Actions[0].Arguments
    exit
}
Register-ScheduledTask -TaskName $name -InputObject $task -Force | Out-Null
