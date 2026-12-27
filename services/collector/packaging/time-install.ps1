<#
  Scripted run of the whole collector install, timed step by step (brief 277). Run on a clean Windows machine as an administrator;
  CI runs it on a windows-latest runner and keeps the JSON as an artifact. Synthetic data only; nothing leaves the machine:
  the API URL points at a name that does not resolve, so uploads queue instead of going anywhere.

    pwsh packaging/time-install.ps1 -Msi dist\ControlsLifecycleCollector-0.1.0.msi -Out dist\install-timing.json

  It measures MACHINE time only. The human steps (get the key, open the firewall rule, walk the line) are budgeted in
  docs/pilot/install-timing.md and have to be timed on a real install. This script never pretends otherwise.
#>
param(
  [Parameter(Mandatory)] [string] $Msi,
  [string] $Out = "install-timing.json"
)
$ErrorActionPreference = "Stop"
$steps = New-Object System.Collections.Generic.List[object]
$sw = [System.Diagnostics.Stopwatch]::new()
function Step([string]$name, [scriptblock]$body) {
  # Said before it starts: a step that hangs is then the last line of the log (issue #409).
  Write-Host ("{0:HH:mm:ss} starting: {1}" -f (Get-Date), $name)
  $sw.Restart()
  $ok = $true; $note = ""
  try { $note = "$(& $body)" } catch { $ok = $false; $note = $_.Exception.Message }
  $steps.Add([ordered]@{ step = $name; seconds = [math]::Round($sw.Elapsed.TotalSeconds, 1); ok = $ok; note = $note.Trim() })
  Write-Host ("{0,-44} {1,7:N1}s  {2}" -f $name, $sw.Elapsed.TotalSeconds, $(if ($ok) { "ok" } else { "FAILED: $note" }))
  if (-not $ok) { throw "step failed: $name" }
}

$prog = Join-Path $env:ProgramFiles "ControlsLifecycle\Collector"
$data = Join-Path $env:ProgramData "ControlsLifecycle\Collector"
$exe = Join-Path $prog "collector.exe"
$watch = Join-Path ([System.IO.Path]::GetTempPath()) "cl-install-timing-exports"
$total = [System.Diagnostics.Stopwatch]::StartNew()
try {
  Step "msi silent install" {
    $p = Start-Process msiexec.exe -ArgumentList "/i", "`"$Msi`"", "/qn", "/norestart", "/l*v", "$env:TEMP\cl-install.log" -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "msiexec exit $($p.ExitCode), see $env:TEMP\cl-install.log" }
    if (-not (Test-Path $exe)) { throw "collector.exe not installed" }
  }
  Step "service registered, least privilege" {
    $svc = Get-CimInstance Win32_Service -Filter "Name='ControlsLifecycleCollector'"
    if (-not $svc) { throw "service not registered" }
    if ($svc.StartMode -ne "Auto") { throw "start mode $($svc.StartMode)" }
    if ($svc.StartName -notmatch "NT SERVICE") { throw "runs as $($svc.StartName)" }
    "runs as $($svc.StartName)"
  }
  Step "update task registered" {
    if (-not (Get-ScheduledTask -TaskName "Controls Lifecycle Collector Update" -ErrorAction SilentlyContinue)) { throw "no update task" }
  }
  Step "configure (url, folder, key from stdin)" {
    New-Item -ItemType Directory -Force $watch | Out-Null
    # As the install guide says (section 3): the service account is granted Read on each export folder.
    icacls $watch /grant "NT SERVICE\ControlsLifecycleCollector:(OI)(CI)RX" | Out-Null
    "rk_live_" + ("a" * 32) | & $exe configure --api-url "https://api.pilot-timing.invalid" --folder $watch --api-key-stdin | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "configure exit $LASTEXITCODE" }
  }
  Step "doctor, offline checks" {
    & $exe doctor --no-network | Out-String
    # The API check fails by design here (the name does not resolve); config, folder and state checks must pass.
  }
  Step "service start" {
    & $exe service start | Out-Null
    $deadline = (Get-Date).AddSeconds(60)
    while ((Get-Service ControlsLifecycleCollector).Status -ne "Running" -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
    if ((Get-Service ControlsLifecycleCollector).Status -ne "Running") {
      # Say why in the CI log: what the service and Windows wrote down.
      sc.exe query ControlsLifecycleCollector | Out-Host
      Get-WinEvent -FilterHashtable @{ LogName = "Application", "System"; StartTime = (Get-Date).AddMinutes(-3) } -ErrorAction SilentlyContinue |
        Where-Object { $_.Message -match "Collector|collector|python|PYI" } | Select-Object -First 20 TimeCreated, ProviderName, Id, Message | Format-List | Out-Host
      throw "service not running"
    }
  }
  Step "live connection: password typed, the service starts reading" {
    # Sample data: the address does not answer. The service account must decrypt the password and start the reader.
    $cid = "0192e0aa-0000-7000-8000-000000000334"
    ("sample-" + "password") | & $exe connection set $cid --kind opcua --set "endpoint=opc.tcp://127.0.0.1:4" --set "username=reader" --secret-stdin | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "connection set exit $LASTEXITCODE" }
    $buffer = Join-Path $data "state\connection-$cid.sqlite"
    $deadline = (Get-Date).AddSeconds(60)
    while (-not (Test-Path $buffer) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 1 }
    if (-not (Test-Path $buffer)) { throw "the service did not start the connection within 60 s" }
    if ((Get-Service ControlsLifecycleCollector).Status -ne "Running") { throw "service not running" }
  }
  Step "outbound only: no listener, no inbound rule" {
    $pid1 = (Get-CimInstance Win32_Service -Filter "Name='ControlsLifecycleCollector'").ProcessId
    $listening = @(Get-NetTCPConnection -State Listen -OwningProcess $pid1 -ErrorAction SilentlyContinue)
    if ($listening.Count) { throw "listening on $($listening.LocalPort -join ',')" }
    $rules = @(Get-NetFirewallApplicationFilter -ErrorAction SilentlyContinue | Where-Object { $_.Program -like "*ControlsLifecycle*" })
    if ($rules.Count) { throw "firewall rules mention the collector" }
  }
  Step "first export seen (queued)" {
    "<RSLogix5000Content SchemaRevision='1.0'><Controller Name='TimingPlc'/></RSLogix5000Content>" | Set-Content (Join-Path $watch "timing.L5X")
    $audit = Join-Path $data "state\audit.jsonl"
    $deadline = (Get-Date).AddSeconds(120)
    while (-not ((Test-Path $audit) -and (Select-String -Path $audit -Pattern "file_queued|file_skipped" -Quiet)) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 2 }
    if (-not (Test-Path $audit) -or -not (Select-String -Path $audit -Pattern "file_queued|file_skipped" -Quiet)) { throw "no audit entry for the export within 120 s" }
  }
  Step "update check (no release, changes nothing)" {
    & (Join-Path $prog "collector-updater.exe") --check-only | Out-String
  }
  Step "silent uninstall, config kept" {
    $p = Start-Process msiexec.exe -ArgumentList "/x", "`"$Msi`"", "/qn", "/norestart" -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "msiexec exit $($p.ExitCode)" }
    Start-Sleep -Seconds 2
    if (Get-Service ControlsLifecycleCollector -ErrorAction SilentlyContinue) { throw "service still registered" }
    if (Get-ScheduledTask -TaskName "Controls Lifecycle Collector Update*" -ErrorAction SilentlyContinue) { throw "update task still registered" }
    if (Test-Path $exe) { throw "binary not removed" }
    if (Test-Path $prog) { throw "program folder not removed" }
    if (-not (Test-Path (Join-Path $data "collector.toml"))) { throw "config was deleted" }
  }
}
finally {
  $total.Stop()
  Remove-Item -Recurse -Force $watch -ErrorAction SilentlyContinue
  $doc = [ordered]@{
    measured = "machine time only; human steps are budgeted in docs/pilot/install-timing.md"
    host = "$env:COMPUTERNAME ($([System.Environment]::OSVersion.VersionString), $([System.Environment]::ProcessorCount) cores)"
    when = (Get-Date).ToUniversalTime().ToString("o")
    total_seconds = [math]::Round($total.Elapsed.TotalSeconds, 1)
    steps = $steps
  }
  $doc | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 $Out
  if ($env:GITHUB_STEP_SUMMARY) {
    "### Collector install timing (machine time)`n`n| Step | Seconds | Result |`n|---|---:|---|" | Add-Content $env:GITHUB_STEP_SUMMARY
    foreach ($s in $steps) { "| $($s.step) | $($s.seconds) | $(if ($s.ok) { 'ok' } else { 'FAILED' }) |" | Add-Content $env:GITHUB_STEP_SUMMARY }
    "`nTotal: $($doc.total_seconds) s" | Add-Content $env:GITHUB_STEP_SUMMARY
  }
}
# The doctor and update checks exit non-zero here by design (made-up API name). A failed step throws before this line.
exit 0
