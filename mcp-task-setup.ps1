# Run once on the mini PC, no admin needed. Makes the hidden task "ContentSummarizer MCP", which runs mcp_server.py from
# this folder every 5 minutes: a repeat is skipped while the server runs, so it is back within 5 minutes of a sign-in or a
# crash. Re-run safe. Undo: Unregister-ScheduledTask 'ContentSummarizer MCP'.
$ErrorActionPreference = 'Stop'
$taskName = 'ContentSummarizer MCP'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "$python does not exist: make the venv first (README.md)." }

$dir = Join-Path $env:LOCALAPPDATA 'ContentSummarizer'
New-Item -ItemType Directory -Force $dir | Out-Null
$cmdFile = Join-Path $dir 'mcp-server.cmd'
$vbsFile = Join-Path $dir 'mcp-server-hidden.vbs'
# UTF-8 mode reaches yt-dlp too, so titles in any script survive. Each start begins a new log.
"@echo off`r`nset PYTHONUTF8=1`r`n`"$python`" `"$PSScriptRoot\mcp_server.py`" > `"$dir\mcp-server.log`" 2>&1" | Set-Content -Encoding ASCII $cmdFile
# Waits for the server, so the task counts as running and its repeats are skipped.
"CreateObject(`"WScript.Shell`").Run `"`"`"$cmdFile`"`"`", 0, True" | Set-Content -Encoding ASCII $vbsFile

$action = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument "//B //Nologo `"$vbsFile`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask $taskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Remove-Item "$dir\mcp-server.log" -ErrorAction SilentlyContinue  # stays while a running server holds it
Start-ScheduledTask $taskName
for ($i = 0; $i -lt 20; $i++) {
  Start-Sleep -Seconds 1
  if (Select-String -Quiet -Path "$dir\mcp-server.log" -Pattern 'listening on port' -ErrorAction SilentlyContinue) { break }
}
if ($i -eq 20) { throw "The server did not start, see $dir\mcp-server.log (is another copy using the port?)" }
"Task '$taskName' is set up. Log: $dir\mcp-server.log. Token file (do not print it): $dir\mcp-token"
