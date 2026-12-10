param(
    [switch]$Unregister,
    [int]$EveryHours = 0,
    [string]$PythonPath
)

$ErrorActionPreference = "Stop"
$taskName = "Pidhauli Public Data Harvester"

if ($Unregister) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Removed scheduled task: $taskName"
    exit 0
}

$repositoryRoot = Split-Path -Parent $PSScriptRoot
if ($EveryHours -eq 0) {
    $EveryHours = 4
    $dotenvPath = Join-Path $repositoryRoot ".env"
    if (Test-Path -LiteralPath $dotenvPath -PathType Leaf) {
        $intervalSetting = Select-String -Path $dotenvPath -Pattern '^\s*HARVEST_INTERVAL_HOURS\s*=\s*(\d+)\s*$' |
            Select-Object -First 1
        if ($intervalSetting) {
            $EveryHours = [int]$intervalSetting.Matches[0].Groups[1].Value
        }
    }
}
if ($EveryHours -lt 1 -or $EveryHours -gt 23) {
    throw "EveryHours must be between 1 and 23 for this repeating Windows task."
}
if (-not $PythonPath) {
    $pythonCommand = Get-Command python -ErrorAction Stop
    $PythonPath = $pythonCommand.Source
}
if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
    throw "Python executable not found: $PythonPath"
}

$now = Get-Date
$nextRun = $now.Date.AddHours($now.Hour).AddMinutes(([Math]::Floor($now.Minute / 5) + 1) * 5)
if ($nextRun -le $now) {
    $nextRun = $nextRun.AddMinutes(5)
}
$trigger = New-ScheduledTaskTrigger -Daily -At $nextRun
$trigger.Repetition = New-CimInstance `
    -Namespace "root/Microsoft/Windows/TaskScheduler" `
    -ClassName "MSFT_TaskRepetitionPattern" `
    -ClientOnly `
    -Property @{
        Interval = "PT${EveryHours}H"
        Duration = "P1D"
        StopAtDurationEnd = $false
    }

$action = New-ScheduledTaskAction `
    -Execute $PythonPath `
    -Argument "-m arbitrage_os.ingestion.scheduler --once" `
    -WorkingDirectory $repositoryRoot
$principal = New-ScheduledTaskPrincipal `
    -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) `
    -LogonType Interactive `
    -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2)

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Description "Harvest configured permitted public sources every $EveryHours hours while this user is signed in." `
    -Force | Out-Null

Write-Output "Registered '$taskName' to run every $EveryHours hours while this user is signed in."
Write-Output "Harvest results are logged under: $repositoryRoot\database\harvester.log"
