# Re-extract every card with the completed GENUS_GUILD tables, then assemble.
# Run with: & pwsh -NoLogo -NoProfile -File reextract3.ps1   (background job)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$py = 'C:\Python312\python.exe'
$env:PYTHONIOENCODING = 'utf-8'
$log = Join-Path $here 'reextract3.log'
function Say($m) { $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m
    $line | Tee-Object -FilePath $log -Append }

Say 'start: archive current cards'
$arch = Join-Path $here 'cards_prev_guild'
New-Item -ItemType Directory -Force -Path $arch | Out-Null
$moved = 0
Get-ChildItem -File $here\cards\cards_*.jsonl | ForEach-Object {
    $dest = Join-Path $arch $_.Name
    if (Test-Path $dest) { Remove-Item -Force $dest }
    Move-Item -Force $_.FullName $dest
    $moved++
}
Say "archived $moved cards"

$jobs = @()
foreach ($s in 0, 6, 12, 18) {
    $e = $s + 6
    $jobs += Start-Process -FilePath $py `
        -ArgumentList @("$here\_p2only.py", '--nshards', '24', '--shard-start', "$s",
                        '--shard-end', "$e", '--max-papers', '24') `
        -WorkingDirectory $here `
        -RedirectStandardError  (Join-Path $here "gq_$s.err") `
        -RedirectStandardOutput (Join-Path $here "gq_$s.out") `
        -WindowStyle Hidden -PassThru
}
Say ("phase2 workers: " + (($jobs | ForEach-Object { $_.Id }) -join ','))
$jobs | ForEach-Object { $_.WaitForExit() }
Say 'phase2 done'

Say 'assembling'
$null = & $py "$here\assemble.py" 2>&1 | Tee-Object -FilePath (Join-Path $here 'reextract3.asm') -Append
Say 'DONE'
