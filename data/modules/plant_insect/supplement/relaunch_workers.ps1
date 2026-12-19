# Relaunch the four mining drivers after a code change, then re-arm the finalize watcher.
# Only run this when no driver is alive: it appends nothing and rewrites resume_pids.txt.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = 'utf-8'
$py = 'C:\Python312\python.exe'

$new = @()
foreach ($s in 0, 6, 12, 18) {
    $end = $s + 6
    $out = "rs_$s.out"
    $err = "rs_$s.err"
    $p = Start-Process -FilePath $py -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $out -RedirectStandardError $err `
        -ArgumentList @('pipeline.py', '--nshards', '24', '--shard-start', "$s",
                        '--shard-end', "$end", '--per-query', '100',
                        '--max-papers', '24', '--rounds', '40')
    $new += $p.Id
    "[launch] shards ${s}..$($end - 1) pid=$($p.Id)"
}
($new -join ',') | Set-Content -Path (Join-Path $PSScriptRoot 'resume_pids.txt') -NoNewline -Encoding ASCII
"[pids] $($new -join ',')"
