param(
    [switch]$RegisterStartup,
    [switch]$AtLogon,
    [string]$StartupFolder = [Environment]::GetFolderPath('Startup')
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$stateDir = Join-Path $env:LOCALAPPDATA 'ShinsegaeHoliday\LocalApps'
$credentialFile = Join-Path $stateDir 'operator-password.xml'

if ($RegisterStartup) {
    $password = Read-Host 'Firebase operator password' -AsSecureString
    if (!$password.Length) { throw 'Enter the Firebase operator password to register startup.' }
    [void][IO.Directory]::CreateDirectory($stateDir)
    # On Windows, Export-Clixml protects a SecureString with the current user's DPAPI key.
    $password | Export-Clixml -LiteralPath $credentialFile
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
    if (Test-Path -LiteralPath $credentialFile) {
        $password = Import-Clixml -LiteralPath $credentialFile
        $env:ADMIN_PASSWORD = [Net.NetworkCredential]::new('', $password).Password
    } else {
        & node --env-file-if-exists=.env -e "process.exit(process.env.ADMIN_PASSWORD ? 0 : 2)"
        if ($LASTEXITCODE -eq 2) {
            if ($AtLogon) { throw 'Run startup-setup.bat to save the operator password.' }
            $password = Read-Host 'Firebase operator password' -AsSecureString
            $env:ADMIN_PASSWORD = [Net.NetworkCredential]::new('', $password).Password
        } elseif ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    do {
        & node --env-file-if-exists=.env local-apps.mjs
        if (!$AtLogon -or $LASTEXITCODE -ne 75) { break }
        Start-Sleep -Seconds 15
    } while ($true)
    exit $LASTEXITCODE
} finally {
    Remove-Item Env:ADMIN_PASSWORD -ErrorAction SilentlyContinue
    $instance.ReleaseMutex()
    $instance.Dispose()
}
