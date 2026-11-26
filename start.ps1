$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
# Let Node parse quoted .env values. Only prompt when no saved credential is set.
& node --env-file-if-exists=.env -e "process.exit(process.env.ADMIN_PASSWORD ? 0 : 2)"
if ($LASTEXITCODE -eq 2) {
    $password = Read-Host 'Firebase operator password' -AsSecureString
    $env:ADMIN_PASSWORD = [Net.NetworkCredential]::new('', $password).Password
} elseif ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
try {
    & node --env-file-if-exists=.env local-apps.mjs
    exit $LASTEXITCODE
} finally {
    Remove-Item Env:ADMIN_PASSWORD -ErrorAction SilentlyContinue
}
