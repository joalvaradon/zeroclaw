$ErrorActionPreference = 'Continue'
$bin = Join-Path $PWD 'target\debug\zeroclaw.exe'  # run from the repository root
$shared = 'C:\zc9390'
$pwsh = (Get-Command pwsh).Source
$plain = Get-Content (Join-Path $shared 'other.pw') -Raw
$secure = ConvertTo-SecureString $plain -AsPlainText -Force
$credential = [pscredential]::new("$env:COMPUTERNAME\zcother", $secure)
$secret = 'zc_secret_that_must_not_leak_9390'
$failures = New-Object System.Collections.Generic.List[string]

$d = Join-Path $env:RUNNER_TEMP 'zc9390cfg'
New-Item -ItemType Directory -Force $d | Out-Null
Set-Content -Path (Join-Path $d 'config.toml') -Encoding utf8NoBOM -Value @"
schema_version = 4
locale = "en"

[security.otp]
enabled = false

[security.estop]
enabled = true
require_otp_to_resume = false
state_file = '$d\estop-state.json'
"@
$env:RUST_LOG = 'off'
$env:LC_ALL = 'C'

function Wait-Ready($log, $seconds) {
  for ($i = 0; $i -lt $seconds; $i++) {
    if ((Test-Path $log) -and (Select-String -Path $log -Pattern '^ready$' -Quiet)) { return $true }
    Start-Sleep -Seconds 1
  }
  return $false
}

# Start the stand-in endpoint as the other user; two ways, the first that works.
function Start-AsOther($pipe, $log) {
  $script = Join-Path $shared 'fake_pipe_9390.ps1'
  $argList = @('-NoProfile', '-File', $script, '-Pipe', $pipe, '-Log', $log)
  try {
    Start-Process -FilePath $pwsh -Credential $credential -LoadUserProfile `
      -WorkingDirectory $shared -ArgumentList $argList `
      -RedirectStandardOutput (Join-Path $shared "$pipe.out") `
      -RedirectStandardError (Join-Path $shared "$pipe.err") | Out-Null
    if (Wait-Ready $log 30) { return 'Start-Process -Credential' }
    Write-Host 'Start-Process -Credential: the endpoint did not come up'
  } catch {
    Write-Host "Start-Process -Credential failed: $($_.Exception.Message)"
  }
  $cmd = Join-Path $shared "$pipe.cmd"
  Set-Content -Path $cmd -Value ('"' + $pwsh + '" -NoProfile -File "' + $script + '" -Pipe ' + $pipe + ' -Log "' + $log + '"') -Encoding ascii
  schtasks /Create /TN $pipe /TR $cmd /SC ONCE /ST 23:59 /RU "$env:COMPUTERNAME\zcother" /RP $plain /F | Out-Host
  schtasks /Run /TN $pipe | Out-Host
  if (Wait-Ready $log 60) { return 'schtasks /RU' }
  return $null
}

function Run-Cli($label, $pipe) {
  $env:ZEROCLAW_SOCKET = "\\.\pipe\$pipe"
  $env:ZEROCLAW_AUTH_TOKEN = $secret
  Write-Host "--- $label"
  Write-Host "`$ ZEROCLAW_SOCKET=$($env:ZEROCLAW_SOCKET) zeroclaw estop status"
  $out = (& $bin --config-dir $d estop status 2>&1 | Out-String)
  $code = $LASTEXITCODE
  Write-Host $out
  Write-Host "[exit $code]"
  return @{ out = $out; code = $code }
}

# ---- negative: the endpoint runs as another user
$log = Join-Path $shared 'other.log'
$how = Start-AsOther 'zc9390-other' $log
if (-not $how) {
  Write-Host 'The endpoint could not be started as another user by either method.'
  Get-ChildItem $shared | Out-Host
  Get-Content (Join-Path $shared 'zc9390-other.err') -ErrorAction SilentlyContinue
  exit 1
}
Write-Host "endpoint as another user started with: $how"
$server = (Select-String -Path $log -Pattern '^server-user ' | Select-Object -First 1).Line
Write-Host $server
if ($server -notmatch 'zcother') { $failures.Add("the endpoint did not run as the other user: $server") }
$r = Run-Cli 'negative: pipe served by another user' 'zc9390-other'
Start-Sleep -Seconds 2
Write-Host '--- what the endpoint received:'
Get-Content $log | Out-Host
if ($r.code -ne 1) { $failures.Add("negative: exit $($r.code), expected 1") }
$named = ($r.out.Contains('does not run as your user') -or $r.out.Contains('could not confirm that its server runs as your user'))
if (-not $named) { $failures.Add('negative: the output names neither the untrusted nor the unidentified server') }
if ($r.out.Contains('does not run as your user')) { Write-Host 'REFUSED AS: server identified as another user' }
if ($r.out.Contains('could not confirm')) { Write-Host 'REFUSED AS: server not identified' }
if ((Get-Content $log -Raw).Contains($secret)) { $failures.Add('negative: THE ENDPOINT RECEIVED THE CREDENTIAL') }
if (-not (Select-String -Path $log -Pattern 'impersonation Identification' -Quiet)) { $failures.Add('negative: the client did not limit the server to identification') }
if (-not (Select-String -Path $log -Pattern 'recv .*"initialize"' -Quiet)) { $failures.Add('negative: the first handshake never reached the endpoint (the test proved nothing)') }

# ---- control: the endpoint runs as this user, the credential must arrive
$log2 = Join-Path $shared 'same.log'
$script = Join-Path $shared 'fake_pipe_9390.ps1'
$same = Start-Process -FilePath $pwsh -PassThru -ArgumentList @('-NoProfile', '-File', $script, '-Pipe', 'zc9390-same', '-Log', $log2)
if (-not (Wait-Ready $log2 30)) { $failures.Add('control: the same-user endpoint never came up') }
else {
  $r2 = Run-Cli 'control: pipe served by this user' 'zc9390-same'
  Start-Sleep -Seconds 2
  Write-Host '--- what the endpoint received:'
  Get-Content $log2 | Out-Host
  if (-not (Select-String -Path $log2 -Pattern 'impersonation Identification' -Quiet)) { $failures.Add('control: the client did not limit the server to identification') }
  if (-not (Get-Content $log2 -Raw).Contains($secret)) { $failures.Add('control: the same-user endpoint did not receive the credential') }
  if ($r2.out.Contains('does not run as your user') -or $r2.out.Contains('could not confirm')) { $failures.Add('control: a same-user server was refused as foreign') }
}
Stop-Process -Id $same.Id -Force -ErrorAction SilentlyContinue

if ($failures.Count -gt 0) {
  Write-Host '=== expectations not met ==='
  $failures | ForEach-Object { Write-Host $_ }
  exit 1
}
Write-Host 'all expectations met'
exit 0
