# Re-extract every card with the two guards added after auditing the first corrected pass
# (next-clause inheritance must name the virus; generic names must not match inside a
# longer virus name), then rebuild the row table and diff it against the previous one.
#
# Phase 1 is skipped on purpose: the hits are unchanged, only the binding rules moved, and
# _p2only.py rebuilds the cards straight from the cached full texts.

$ErrorActionPreference = 'Stop'
$dir = 'D:\桌面\C-host_classify\plant_virus_db_pipeline\8.plant-insect\supplement'
Set-Location $dir
$env:PYTHONIOENCODING = 'utf-8'
$py = 'C:\Python312\python.exe'
$log = Join-Path $dir 'reextract2.log'

function Say($m) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m
    Add-Content -Path $log -Value $line
    Write-Host $line
}

# keep the previous pass for the diff, not for assembly
$prev = Join-Path $dir 'cards_prev_fix'
New-Item -ItemType Directory -Force -Path $prev | Out-Null
$moved = 0
Get-ChildItem (Join-Path $dir 'cards') -Filter 'cards_*.jsonl' -ErrorAction SilentlyContinue |
    ForEach-Object { Move-Item $_.FullName -Destination $prev -Force; $moved++ }
Say "archived $moved cards to cards_prev_fix"

Say 'phase2 re-extraction starting (4 workers)'
$procs = @()
foreach ($start in 0, 6, 12, 18) {
    $end = $start + 6
    $err = Join-Path $dir ("ry_{0}.err" -f $start)
    $outf = Join-Path $dir ("ry_{0}.out" -f $start)
    $a = @('_p2only.py', '--nshards', '24', '--shard-start', "$start",
           '--shard-end', "$end", '--max-papers', '24')
    $procs += Start-Process -FilePath $py -ArgumentList $a -NoNewWindow `
        -RedirectStandardError $err -RedirectStandardOutput $outf -PassThru
}
Say ('phase2 pids: ' + (($procs | ForEach-Object { $_.Id }) -join ','))
$procs | ForEach-Object { $_.WaitForExit() }
Say 'phase2 finished'

Copy-Item (Join-Path $dir 'supplement_rows.tsv') (Join-Path $dir 'supplement_rows_prev.tsv') -Force
Say 'assembling'
& $py assemble.py 2>&1 | Tee-Object -FilePath (Join-Path $dir 'reextract2_assemble.out') |
    ForEach-Object { Add-Content -Path $log -Value $_ }
Say 'DONE'
