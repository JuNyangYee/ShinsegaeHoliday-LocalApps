param([switch]$ResetPassword)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

function Install-Runtime($id, $url, $sha256) {
    Write-Host "Installing $id..."
    if (Get-Command winget.exe -ErrorAction SilentlyContinue) {
        & winget.exe install --id $id --exact --source winget --silent --accept-package-agreements --accept-source-agreements
        $needsInstaller = $LASTEXITCODE -ne 0
    } else { $needsInstaller = $true }

    # Standalone installers are also available on x64 Windows PCs without WinGet.
    if ($needsInstaller) {
        $arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
        if ($arch -ne 'AMD64') { throw "Install Windows App Installer (WinGet), then run setup.bat again for $arch." }
        $installer = Join-Path ([IO.Path]::GetTempPath()) (([guid]::NewGuid()).ToString('N') + '-' + [IO.Path]::GetFileName($url))
        try {
            [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -Uri $url -OutFile $installer -UseBasicParsing
            if ((Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash -ne $sha256) {
                throw "Downloaded $id installer failed SHA256 verification."
            }
            if ($installer.EndsWith('.msi')) {
                $result = Start-Process msiexec.exe -ArgumentList ('/i "' + $installer + '" /passive /norestart') -Verb RunAs -Wait -PassThru
            } else {
                $result = Start-Process -FilePath $installer -ArgumentList '/passive InstallAllUsers=0 PrependPath=1 Include_test=0' -Wait -PassThru
            }
            if ($result.ExitCode -notin @(0,3010)) { throw "$id installer exited with $($result.ExitCode)." }
        } finally {
            if (Test-Path -LiteralPath $installer) { Remove-Item -LiteralPath $installer }
        }
    }
    # Load the installer-updated PATH into this already-running setup process.
    $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' +
        [Environment]::GetEnvironmentVariable('Path','User') + ';' + $env:Path
}

function Find-Node {
    foreach ($candidate in @(Get-Command node.exe -All -ErrorAction SilentlyContinue)) {
        $version = & $candidate.Source -p 'process.versions.node'
        $npm = Join-Path (Split-Path $candidate.Source) 'npm.cmd'
        if ($LASTEXITCODE -eq 0 -and [version]$version -ge [version]'24.12.0' -and (Test-Path -LiteralPath $npm)) {
            return $candidate.Source
        }
    }
}

function Find-Python {
    $candidates = @(Get-Command py.exe,python.exe -All -ErrorAction SilentlyContinue)
    foreach ($candidate in $candidates) {
        $arguments = @('-I', '-c', 'import sys; print(sys.executable) if sys.version_info >= (3,11) else sys.exit(1)')
        if ($candidate.Name -eq 'py.exe') { $arguments = @('-3') + $arguments }
        elseif ($candidate.Source -like '*\Microsoft\WindowsApps\python.exe') { continue }
        $path = & $candidate.Source @arguments
        if ($LASTEXITCODE -eq 0 -and $path -and (Test-Path -LiteralPath $path -PathType Leaf)) { return $path }
    }
}

$node = Find-Node
if (!$node) {
    Install-Runtime 'OpenJS.NodeJS.LTS' 'https://nodejs.org/dist/v26.13.1/node-v26.13.1-x64.msi' '0398ced8446e119478c724d1aa37c5afd6aa1a76fceab12787eb9714c5ed8b45'
    $node = Find-Node
    if (!$node) { throw 'Could not find Node.js 24.12+ and npm after installation.' }
}
$nodeDir = Split-Path $node
$env:Path = $nodeDir + ';' + $env:Path

$python = Find-Python
if (!$python) {
    Install-Runtime 'Python.Python.3.13' 'https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe' '5da012101ba2e17113a9a1cd901e9ce1441086f2b7ecb5de06ec94163899a190'
    $python = Find-Python
    if (!$python) { throw 'Could not find Python 3.11+ after installation.' }
}

& $python -m venv .venv
if ($LASTEXITCODE -ne 0) { throw 'Python environment setup failed.' }
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Python package installation failed.' }
& (Join-Path $nodeDir 'npm.cmd') ci
if ($LASTEXITCODE -ne 0) { throw 'Node package installation failed.' }

function Get-ReceiptDriver {
    Get-PrinterDriver -ErrorAction SilentlyContinue | Where-Object Name -Match 'BIXOLON.*(SRP-350III|BK3)' | Select-Object -First 1
}
if (!(Get-ReceiptDriver)) {
    Write-Host 'Select your BIXOLON receipt printer model and USB port in the driver installer.'
    $driver = Join-Path $PSScriptRoot 'installers\Software_POS_Windows_Driver_V5.2.2.exe'
    $result = Start-Process -FilePath $driver -Wait -PassThru
    if ($result.ExitCode -notin @(0,3010) -or !(Get-ReceiptDriver)) { throw 'BIXOLON receipt driver setup is incomplete.' }
}

if (!(Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
$stateDir = Join-Path $env:LOCALAPPDATA 'ShinsegaeHoliday\LocalApps'
$credential = Join-Path $stateDir 'operator-password.xml'
& $node --env-file=.env -e "process.exit(process.env.ADMIN_PASSWORD ? 0 : 2)"
if ($LASTEXITCODE -notin @(0,2)) { throw 'Could not load .env.' }
if ($ResetPassword -or ($LASTEXITCODE -eq 2 -and !(Test-Path -LiteralPath $credential))) {
    $password = Read-Host 'Firebase operator password' -AsSecureString
    if (!$password.Length) { throw 'Enter the operator password to complete setup.' }
    [void][IO.Directory]::CreateDirectory($stateDir)
    $password | Export-Clixml -LiteralPath $credential
}
Write-Host 'Setup complete. Run run.bat to start LocalApps.'
