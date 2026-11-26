$ErrorActionPreference = 'Stop'
# Only present hardware nodes are evidence of a connected printer. Windows keeps the queue after unplugging USB.
$devices = @(Get-PnpDevice -PresentOnly | Where-Object {
    ($_.InstanceId -like 'USB\VID_1504*' -or $_.InstanceId -like 'USBPRINT\*') -and
    ($_.FriendlyName -match '(?i)BIXOLON.*(SRP[- ]?350III|BK3)' -or $_.InstanceId -match '(?i)USBPRINT\\BIXOLON.*(SRP[-_ ]?350III|BK3)')
})
if (!$devices.Count) { 'disconnected' }
elseif (@($devices | Where-Object Status -ne 'OK').Count) { 'error' }
else { 'connected' }
