param([switch]$AtLogon, [switch]$RegisterPrinter)

$ErrorActionPreference = 'Stop'
$credentialFile = Join-Path $env:LOCALAPPDATA 'ShinsegaeHoliday\LocalApps\operator-password.xml'

if (Test-Path -LiteralPath $credentialFile) {
    $password = Import-Clixml -LiteralPath $credentialFile
    $env:ADMIN_PASSWORD = [Net.NetworkCredential]::new('', $password).Password
} else {
    & node --env-file-if-exists=.env -e "process.exit(process.env.ADMIN_PASSWORD ? 0 : 2)"
    if ($LASTEXITCODE -eq 2) {
        if ($AtLogon) { throw 'Run setup.bat to save the operator password.' }
        $password = Read-Host 'Firebase operator password' -AsSecureString
        $env:ADMIN_PASSWORD = [Net.NetworkCredential]::new('', $password).Password
    } elseif ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
do {
    $nodeArgs = @('--env-file-if-exists=.env', 'local-apps.mjs')
    if ($RegisterPrinter) { $nodeArgs += '--register-printer' }
    & node @nodeArgs
    if ($LASTEXITCODE -ne 75 -or $RegisterPrinter) { break }
    Write-Host 'Firebase is temporarily unavailable. Retrying startup in 15 seconds...'
    Start-Sleep -Seconds 15
} while ($true)
exit $LASTEXITCODE
