# =====================================================================
#  修复 yun.biocloudai.cn 解析错误（校园内网 DNS 返回过期 IP）
#  用法：右键本文件 → "使用 PowerShell 运行"（会弹 UAC，点"是"）
#  作用：在 hosts 写入 218.205.37.74 yun.biocloudai.cn，然后刷新 DNS 缓存
#  安全：只动本域名相关行；改动前自动备份；原子写入 + 全程日志
#
#  背景：内网 DNS 192.168.199.54 / 10.16.1.1 把该域名解析为已失效的
#        103.215.36.192（全端口拒绝）。公共 DNS 正确值 218.205.37.74。
#  日志：C:\ProgramData\iyun31_hosts_fix.log
# =====================================================================

$Domain = 'yun.biocloudai.cn'
$GoodIP = '218.205.37.74'
$Marker = '# yun-bio-cloud (fixed)'
$Log    = 'C:\ProgramData\iyun31_hosts_fix.log'

function L($m) {
    try { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $m" | Out-File -LiteralPath $Log -Append -Encoding UTF8 } catch {}
    Write-Host $m
}

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent(
           )).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host '需要管理员权限，正在请求提权（请在 UAC 窗口点"是"）...' -ForegroundColor Yellow
    Start-Process -FilePath 'powershell.exe' `
        -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File',"`"$PSCommandPath`"" `
        -Verb RunAs
    exit
}

L '=== START ==='
$Hosts = "$env:WINDIR\System32\drivers\etc\hosts"
L "hosts = $Hosts  (before: $((Get-Item -LiteralPath $Hosts -ErrorAction SilentlyContinue).Length) bytes)"

# ---- 1. 读取现有内容；若文件缺失/为空则从备份恢复，避免丢 localhost ----
$lines = @()
if (Test-Path -LiteralPath $Hosts) { $lines = @(Get-Content -LiteralPath $Hosts -Encoding UTF8) }
if ($lines.Count -eq 0) {
    $prev = Get-ChildItem "$env:WINDIR\System32\drivers\etc\hosts.bak_*" -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($prev) { $lines = @(Get-Content -LiteralPath $prev.FullName -Encoding UTF8); L "hosts 为空，已从 $($prev.Name) 恢复 $($lines.Count) 行" }
}
if (-not ($lines | Where-Object { $_ -match '^\s*127\.0\.0\.1\s+localhost' })) {
    $lines = @('127.0.0.1 localhost') + $lines
    L '补回 127.0.0.1 localhost'
}

# ---- 2. 备份 ----
$bak = "$Hosts.bak_$(Get-Date -Format 'yyyyMMdd_HHmmss')"
Copy-Item -LiteralPath $Hosts -Destination $bak -Force -ErrorAction SilentlyContinue
L "备份 -> $bak"

# ---- 3. 过滤旧条目，追加新记录 ----
$out = New-Object System.Collections.Generic.List[string]
foreach ($l in $lines) {
    if ($l -match [regex]::Escape($Marker)) { continue }
    if ($l -notmatch '^\s*#' -and $l -match [regex]::Escape($Domain)) { L "移除旧记录: $l"; continue }
    $out.Add($l)
}
while ($out.Count -gt 0 -and $out[$out.Count - 1].Trim() -eq '') { $out.RemoveAt($out.Count - 1) }
$out.Add('')
$out.Add("$Marker  internal DNS returns stale 103.215.36.192")
$out.Add("$GoodIP`t$Domain")

# ---- 4. 原子写入（不依赖 Set-Content，避免被截断成 0 字节）----
$text = ($out -join "`r`n") + "`r`n"
[System.IO.File]::WriteAllText($Hosts, $text, (New-Object System.Text.UTF8Encoding($false)))
$after = (Get-Item -LiteralPath $Hosts).Length
L "写入完成: $after bytes / $($out.Count) 行"

if ($after -eq 0 -or $after -lt 20) {
    L '!! 写入异常，正在回滚 !!'
    Copy-Item -LiteralPath $bak -Destination $Hosts -Force
    L "已回滚，当前 $((Get-Item -LiteralPath $Hosts).Length) bytes"
    Read-Host '写入失败已回滚，按回车退出'
    exit 1
}

# ---- 5. 刷新 DNS 并验证 ----
ipconfig /flushdns  | Out-Null
Clear-DnsClientCache
Start-Sleep -Milliseconds 800
$ip = (Resolve-DnsName $Domain -Type A -ErrorAction SilentlyContinue |
       Where-Object { $_.IPAddress } | Select-Object -First 1).IPAddress
L "解析结果: $ip"

Write-Host ''
if ($ip -eq $GoodIP) {
    Write-Host "OK  解析正确: $Domain -> $ip" -ForegroundColor Green
} else {
    Write-Host "WARN  解析仍为 '$ip'（期望 $GoodIP）；hosts 已写入，重开浏览器或稍候再试" -ForegroundColor Yellow
}
foreach ($p in 2522, 2587) {
    $ok = Test-NetConnection -ComputerName $GoodIP -Port $p -InformationLevel Quiet -WarningAction SilentlyContinue
    L "port $p = $ok"
    Write-Host ("    端口 {0}: {1}" -f $p, $(if ($ok) { '通' } else { '不通' }))
}
Write-Host ''
Write-Host "RStudio: http://$Domain`:2587/" -ForegroundColor Cyan
Write-Host '（修好前也可直接用 IP: http://218.205.37.74:2587/）'
Write-Host "日志: $Log"
L '=== END ==='
Read-Host '按回车关闭'
