param(
    [switch]$RegisterStartup,
    [switch]$RegisterPrinter,
    [switch]$AtLogon,
    [string]$StartupFolder = [Environment]::GetFolderPath('Startup')
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

if ($RegisterStartup) {
    [void][IO.Directory]::CreateDirectory($StartupFolder)
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $StartupFolder 'Shinsegae Holiday LocalApps.lnk'))
    $link.TargetPath = Join-Path $PSHOME 'powershell.exe'
    $link.Arguments = '-NoProfile -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -AtLogon'
    $link.WorkingDirectory = $PSScriptRoot
    $link.WindowStyle = 7
    $link.Save()
    exit 0
}

$instance = [Threading.Mutex]::new($false, 'Local\ShinsegaeHoliday.LocalApps')
try { $ownsInstance = $instance.WaitOne(0) }
catch [Threading.AbandonedMutexException] { $ownsInstance = $true }
if (!$ownsInstance) {
    Write-Host 'LocalApps is already running in this Windows session.'
    $instance.Dispose()
    exit 0
}
try {
    & node (Join-Path $PSScriptRoot 'update-at-start.mjs')
    & (Join-Path $PSScriptRoot 'run-installed.ps1') -AtLogon:$AtLogon -RegisterPrinter:$RegisterPrinter
    exit $LASTEXITCODE
} finally {
    Remove-Item Env:ADMIN_PASSWORD -ErrorAction SilentlyContinue
    $instance.ReleaseMutex()
    $instance.Dispose()
}
