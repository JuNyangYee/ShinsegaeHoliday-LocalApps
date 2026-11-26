param([Parameter(Mandatory=$true)][string]$DeviceId, [Parameter(Mandatory=$true)][int]$ParentPid)
$ErrorActionPreference = 'Stop'
Add-Type -Path (Join-Path $PSScriptRoot 'UsbTagInput.cs') -ReferencedAssemblies System.Windows.Forms,System.Drawing
[UsbTagInput]::Listen($DeviceId, $ParentPid)
