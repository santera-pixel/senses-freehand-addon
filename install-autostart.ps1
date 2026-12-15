# Adds Senses to this user's logon: copies the startup helper into the Startup folder (no admin needed).
$target = Join-Path ([Environment]::GetFolderPath('Startup')) 'senses.vbs'
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'senses-startup.vbs') -Destination $target -Force
Write-Output "logon startup: $target"
