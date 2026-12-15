# Removes the logon startup added by install-autostart.ps1.
$target = Join-Path ([Environment]::GetFolderPath('Startup')) 'senses.vbs'
if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Force }
Write-Output "removed: $target"
