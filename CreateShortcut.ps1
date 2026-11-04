$ErrorActionPreference='Stop'
$ws=New-Object -ComObject WScript.Shell
$desktop=[Environment]::GetFolderPath('Desktop')
$temp=Join-Path $env:TEMP ('LegalDesk-'+[guid]::NewGuid().ToString()+'.lnk')
$link=$ws.CreateShortcut($temp)
$link.TargetPath=Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$link.Arguments='-NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "'+(Join-Path $PSScriptRoot 'launcher.ps1')+'"'
$link.WorkingDirectory=$PSScriptRoot
$link.IconLocation=(Join-Path $PSScriptRoot 'legal-desk.ico')+',0'
$link.Save()
Copy-Item -LiteralPath $temp -Destination (Join-Path $desktop 'Legal Desk.lnk') -Force
Write-Host 'Desktop shortcut created.'