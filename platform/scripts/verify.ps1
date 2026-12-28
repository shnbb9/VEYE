# The local release gate: every suite a push needs, in order, stopping at the
# first that fails, with a receipt of exactly what ran on exactly which code.
#
#   .\scripts\verify.ps1              everything except the browser suite
#   .\scripts\verify.ps1 -Browser     and the browser suite (needs the local stack up)
#   .\scripts\verify.ps1 -Only node,typecheck     some of it; the receipt says so
#
# Windows PowerShell does not stop when a program fails: `$ErrorActionPreference`
# is about cmdlets. This script used to run the backend suite, ignore its result and
# finish with the exit code of whatever came last (found 28 Dec 2026). Now each
# program's exit code is read, and a suite that reports nothing counts as failed.
#
# ruff and mypy live apart from the API's own packages. Once, in platform/api:
#   python -m venv .venv-tools; .venv-tools\Scripts\python -m pip install -r requirements/tools.txt
#
# The receipt is artifacts/gate/<commit>-<time>.json. `complete` is true only when
# every suite ran, on committed code, and passed: anything else is not a release.
[CmdletBinding()]
param([switch]$Browser, [string[]]$Only = @(), [string]$Plant = '')

$platform = Split-Path -Parent $PSScriptRoot
$repo = Split-Path -Parent $platform
$log = Join-Path $env:TEMP ("veye-gate-" + [guid]::NewGuid().ToString('N') + '.log')

$Only = @($Only -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })   # `-File` hands "a,b" over as one word
$steps = @(
  @{ name = 'pytest';    in = "$platform\api"; run = '.venv\Scripts\python.exe -m pytest -o addopts="" -q -p no:cacheprovider -W ignore'; count = '(\d+) passed' }
  @{ name = 'ruff';      in = "$platform\api"; run = '.venv-tools\Scripts\ruff.exe check app'; count = '' }
  @{ name = 'mypy';      in = "$platform\api"; run = "`"$platform\api\.venv-tools\Scripts\mypy.exe`" --python-executable `"$platform\api\.venv\Scripts\python.exe`""; count = '' }
  @{ name = 'typecheck'; in = "$platform\web"; run = 'npx tsc --noEmit -p tsconfig.json'; count = '' }
  @{ name = 'lint';      in = "$platform\web"; run = 'npm run lint'; count = '' }
  @{ name = 'build';     in = "$platform\web"; run = 'npm run build'; count = '' }
)
# The node suites are the ones the workflow lists, so the two cannot drift.
$listed = Select-String -Path "$repo\.github\workflows\ci.yml" -Pattern 'run:\s*(node \S+\.test\.js)' | ForEach-Object { $_.Matches[0].Groups[1].Value }
if (@($listed).Count -lt 8) { Write-Host "Only $(@($listed).Count) node suites found in ci.yml: the list could not be read."; exit 2 }
foreach ($suite in $listed) { $steps += @{ name = 'node'; in = $repo; run = $suite; count = '' } }
if ($Browser) { $steps += @{ name = 'browser'; in = "$platform\web"; run = 'npm run e2e'; count = '(\d+) passed' } }
if ($Plant) { $steps = @(@{ name = 'planted'; in = $repo; run = $Plant; count = '' }) + $steps }   # to prove that a failure stops the gate
$all = $steps.Count
if ($Only.Count) { $steps = @($steps | Where-Object { $Only -contains $_.name -or $_.name -eq 'planted' }) }
if (-not $steps.Count) { Write-Host "Nothing is called '$($Only -join ', ')'."; exit 2 }

$sha = (git -C $repo rev-parse HEAD).Trim()
$dirty = @(git -C $repo status --porcelain --untracked-files=no).Count
$database = if ($env:VEYE_TEST_DATABASE_URL -like 'postgres*') { 'postgresql' } else { 'sqlite' }
$ran = @(); $failed = $null
foreach ($step in $steps) {
  Write-Host ("{0,-10} {1}" -f $step.name, $step.run)
  $clock = [Diagnostics.Stopwatch]::StartNew()
  # Through cmd, both streams to a file: PowerShell 5.1 turns a program's stderr into errors of its own.
  Push-Location $step.in
  try { cmd /c "$($step.run) > `"$log`" 2>&1"; $code = $LASTEXITCODE } finally { Pop-Location }
  $text = if (Test-Path $log) { [IO.File]::ReadAllText($log) } else { '' }
  $passed = $null
  if ($step.count) {
    $found = [regex]::Matches($text, $step.count)
    if ($found.Count) { $passed = [int]$found[$found.Count - 1].Groups[1].Value } elseif ($code -eq 0) { $code = 97 }   # said nothing was run
  }
  $skipped = if ($text -match '(\d+) skipped') { [int]$Matches[1] } else { 0 }
  $ran += [ordered]@{ name = $step.name; command = $step.run; exit = $code; passed = $passed; skipped = $skipped; seconds = [int]$clock.Elapsed.TotalSeconds }
  if ($code -ne 0) {
    $failed = $step.name
    Write-Host "FAILED ($code). The end of what it said:"
    ($text -split "`r?`n") | Where-Object { $_.Trim() } | Select-Object -Last 25 | ForEach-Object { Write-Host "  $_" }
    break
  }
}
Remove-Item $log -ErrorAction SilentlyContinue

$complete = (-not $failed) -and $Browser -and ($ran.Count -eq $all) -and ($dirty -eq 0) -and (-not $Plant)
$receipt = [ordered]@{ commit = $sha; uncommitted_files = $dirty; at = (Get-Date).ToString('s'); backend_database = $database; complete = $complete; failed = $failed; steps = $ran }
$folder = Join-Path $repo 'artifacts\gate'
New-Item -ItemType Directory -Force $folder | Out-Null
$file = Join-Path $folder ("{0}-{1}.json" -f $sha.Substring(0, 7), (Get-Date -Format 'yyyyMMdd-HHmmss'))
[IO.File]::WriteAllText($file, ($receipt | ConvertTo-Json -Depth 5))
Write-Host "Receipt: $file"
if ($failed) { exit 1 }
if ($complete) { Write-Host 'PASSED: a complete gate on committed code.' }
else { Write-Host 'Passed what was asked. Not a release gate: it needs -Browser, no -Only, and nothing uncommitted.' }
exit 0
