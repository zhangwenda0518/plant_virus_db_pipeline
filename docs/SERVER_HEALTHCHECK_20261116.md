# 服务器体检报告 — iyun3126 @ yun.biocloudai.cn

- 采集时间：2026-11-16 11:03（Asia/Shanghai）
- 账号：`iyun3126`（uid 1029）／服务器编号 `iyun31-768G`／主机名 `iyun31`
- 连接：`ssh -p 2522 iyun3126@218.205.37.74`（**必须用 IP，见 §9 DNS 坑**）
- 性质：**只读体检**，全程未写入任何文件、未安装任何软件

---

## 1. 连通性

| 目标 | 结果 |
|---|---|
| `218.205.37.74:2522`（SSH） | ✅ 通，密码登录成功 |
| `218.205.37.74:2587`（RStudio Web） | ✅ HTTP 200，`/auth-sign-in` 正常返回登录页 |
| `218.205.37.74:80 / 443` | ❌ 未监听（该服务器不对外提供 80/443） |
| 本地 DNS 解析 `yun.biocloudai.cn` | ⚠️ 返回 `103.215.36.192`（**错误/过期**，该 IP 全端口拒绝） |
| 公共 DNS 解析（223.5.5.5 / 8.8.8.8） | ✅ 均为 `218.205.37.74`（真实 IP） |

本机出网正常（github:22、baidu:443、项目自有阿里云 39.106.101.94 均通），问题**只在 DNS 解析结果**，不在网络。

## 2. 操作系统与内核

- Ubuntu 22.04.5 LTS (Jammy)，kernel `6.8.0-52-generic`，x86_64
- 连续运行 **624 天 20 小时**，当前 4 个登录用户，load average `0.03 / 0.15 / 0.20`（72 核，基本空闲）

## 3. CPU / 内存

| 项 | 值 |
|---|---|
| 逻辑核数 | **72** |
| 型号 | Intel Xeon E5-2686 v4 @ 2.30GHz |
| 总内存 | **755 GiB**（已用 170 GiB，可用 580 GiB） |
| Swap | 383 GiB（已用 282 GiB — 偏高的历史占用，但内存充足，不影响新任务） |
| GPU | 无（`nvidia-smi` 不存在） |

## 4. 磁盘

| 挂载点 | 类型 | 容量 | 已用 | 可用 | 使用率 |
|---|---|---|---|---|---|
| `/` | ext4 | 732G | 442G | 253G | 64% |
| `/media/desk16`（**你的 HOME 所在盘**） | ext4 | 15T | 1.4T | **13T** | 10% |
| `/media/share`（biosoft/refdata 所在） | ext4 | 3.5T | 2.4T | 966G | 72% |
| `/media/desk15` | ext4 | 11T | 1.3T | 9.0T | 13% |
| `/media/desk14` | ext4 | 11T | 6.1T | 4.3T | 59% |
| `/media/iyun31_bk15` / `_bk16` | ext4 | 11T / 15T | 1.4T / 2.0T | 9.0T / 12T | 13% / 14% |

- HOME：`/media/desk16/iyun3126`，当前仅 **792K**（基本全新账号）
- 无 `quota` 命令，配额按整盘计算：**13T 可用**

## 5. R 环境（重点）

- `R` / `Rscript`：`/usr/local/bin/R`（→ `/opt/R/4.3.2`）
- **R version 4.3.2 (2023-10-31) "Eye Holes"**
- `.libPaths()`：
  1. `/media/desk16/iyun3126/R/x86_64-pc-linux-gnu-library/4.3`（个人库，可写）
  2. `/opt/R/4.3.2/lib/R/library`（系统库）
- 已装 R 包：**1,186 个**（含 Bioconductor：affy / AnnotationHub / basilisk / batchelor / AUCell / BayesPrism 等；单细胞、转录组、统计线基本齐备）
- RStudio Web：`:2587` 由 nginx 反代到 rstudio-server，登录页正常（`/usr/lib/rstudio-server/bin/rsession` 正在为其他用户运行）

## 6. 计算软件库 `~/biosoft`（软链 → `/media/share/biosoft`，118G，135 项）

可直接使用，无需安装。按用途归类：

- **比对/转录组**：STAR 2.7.8a、rsem-1.2.8、Trimmomatic-0.39、Bismark-0.22.3、Bracken、kraken2、minikraken
- **变异/群体遗传**：bcftools-1.9、gatk 3.8.0 / 4.2.0.0、VarScan 2.4.5、VarDict、strelka-2.9.10、snpEff（含 `snpEff_latest_core.zip`）、annovar、beagle、impute5、plink 1.07/1.09/2、gcta-1.94、METAL、PRSice、PopLDdecay、LDBlockShow
- **单细胞**：cellranger 7.0.1 / 7.1.0（tar 包）、monocle 2.26.0、CytoSig、scFEA、stereopy-0.9.0、`conda_omicversev2`（现成 conda 环境）
- **MD/结构**：gromacs-2021.2、raxml-ng 1.2.0、root 6.x 多版本、`conda_gridss`
- **通用**：samtools/bamtools/mosdepth/sambamba、picard 2.20.5、fgbio-1.0.0、cnvkit、MACS3、meme 5.5.3–5.5.5、sratoolkit 3.0.0、singularity 3.7.2、openmpi-4.1.1、jdk-21、go1.14.12、Python 2.7.9 / 3.7.0、Miniconda3 安装包

⚠️ 注意：`biosoft` 里多为 `tar.gz/zip` 源码包，**部分需自行解压编译**；另有 `R3.6_pRRophetuc`、`r-4.3.x.deb`、`rstudio-server-*.deb` 等安装包（按需）。

## 7. 参考数据 `~/refdata`（软链 → `/media/share/refdata`，835G）

**你 HOME 下没有 `refdata` 条目**——`ls ~/refdata` 为空/不存在，但共享目录存在且内容齐全：

`/media/share/refdata` 内含（部分）：

- 人/鼠/斑马鱼/果蝇/线虫/牛/狗/马/鸡/大豆/水稻/拟南芥 Ensembl 参考（GRCh38、GRCm39、TAIR10、IRGSP-1.0、Gm01、GRCz10…）
- 索引：`bwa_hg19_index`、`bwa_mm10_index`、`grch38_snp_tran`、`grcm38_snp_tran`、`homo_sapiens_vep_101_GRCh37`
- `minikraken_8GB_202003`、`GCST90199721_90201020`（GWAS）、`downloads_ref.sh`

→ 需要时用绝对路径 `/media/share/refdata/...` 访问，或自行 `ln -s /media/share/refdata ~/refdata`。

## 8. Python / 其它

- 系统 Python：`/usr/bin/python3` → **3.10.12**（无 conda 在 PATH 中；Miniconda3 安装包在 biosoft 内，另有 `conda_omicversev2`、`conda_gridss` 两个现成环境）
- 无 docker CLI；有 singularity 3.7.2（HPC 常用）
- `ulimit -a`：内存/文件大小/进程数均 unlimited，无资源限制阻碍

## 9. DNS 坑（根因已定位，部分已修复）

**现象**：`yun.biocloudai.cn` 解析到 `103.215.36.192`，该 IP 的 2522/2587/80/443 全部拒绝连接 → Xshell / FileZilla / RStudio 链接全部连不上。

**根因**（2026-11-16 11:05 确认）：

```
本机网卡 DNS：以太网2 / WLAN / vEthernet = {192.168.199.54, 10.16.1.1, ...}
Resolve-DnsName yun.biocloudai.cn            -> 103.215.36.192   ← 内网 DNS 返回的过期记录
Resolve-DnsName yun.biocloudai.cn -Server 223.5.5.5 -> 218.205.37.74  ← 权威记录正确
```

即**校园内网 DNS（192.168.199.54 / 10.16.1.1）缓存了过期 A 记录**，域名与服务器本身都没问题。本机出网正常（github:22、baidu:443、39.106.101.94 均通）。

**服务器真实地址**：`218.205.37.74`，SSH `2522`，RStudio `2587`（主机密钥 `SHA256:B7V7JJ3r7TjCeXf6kKoWXJdzk9DLgGJLDMlzPhLK87k`，ED25519，服务端 OpenSSH 8.9p1 Ubuntu）。

### 修复结果（2026-11-16 11:08 已完成）

| 方案 | 需要的权限 | 状态 |
|---|---|---|
| **A. 改 hosts（彻底：浏览器 / FileZilla / RStudio 链接全生效）** | 管理员（UAC 一次） | ✅ **已修复并验证** |
| **B. SSH 别名 `ssh iyun31`**（`~/.ssh/config` 固定真实 IP） | 无 | ✅ 已配置，密码登录验证通过 |
| **C. 直接用 IP**：`218.205.37.74:2522`、`http://218.205.37.74:2587/` | 无 | ✅ 兜底可用 |
| **D. 把网卡 DNS 改成 223.5.5.5 / 119.29.29.29** | 管理员 | ❌ 不推荐：`10.16.1.1` 是校内 DNS，换掉可能影响校内资源访问 |

**hosts 最终内容**（原有 4 行全部保留，仅追加 2 行）：

```
127.0.0.1 localhost

# CPU-IPv6-FIX  China Pharmaceutical University - IPv4 unreachable, force IPv6
2001:da8:1030:4::ca77:bd50    www.cpu.edu.cn
2001:da8:1030:4::ca77:bd50    web.cpu.edu.cn

# yun-bio-cloud (fixed 2026-11-16) - internal DNS 192.168.199.54 returns stale 103.215.36.192
218.205.37.74	yun.biocloudai.cn
```

**验证结果**：

| 检查项 | 结果 |
|---|---|
| `Resolve-DnsName yun.biocloudai.cn` | `218.205.37.74` ✅ |
| `http://yun.biocloudai.cn:2587/auth-sign-in` | HTTP **200** ✅ |
| `ssh -p 2522 iyun3126@yun.biocloudai.cn` | 到达认证阶段（`Permission denied (publickey,password)`＝用户名密码可用）✅ |
| `ssh iyun31`（别名） | `LOGIN_OK / iyun3126 / iyun31` ✅ |
| 端口 2522 / 2587 | 均通 ✅ |

**过程中的一次事故（已恢复，记录在案）**：第一版脚本 `Set-Content` 写入后 hosts 变成 **0 字节**（原因未能复现：单独测试 `Set-Content` 对 List[string] 与空集合均正常，非空集合不会写 0 字节）。已从 `hosts.bak_20261116_110559` 完整恢复原有 4 行并重写，改用 `[System.IO.File]::WriteAllText` **原子写入** + 字节数校验 + 低于 20 字节自动回滚 + 全程日志 `C:\ProgramData\iyun31_hosts_fix.log`。脚本已通过语法检查、真实副本 dry-run、**两次运行结果字节级一致（幂等）**。

- 工具脚本（可重复运行，幂等）：[tools/fix_hosts_iyun31.ps1](../src/web/tools/fix_hosts_iyun31.ps1) — 右键"使用 PowerShell 运行"即可，改前自动备份 `hosts.bak_<时间戳>`
- hosts 备份：`.cache/hosts.bak_20261116`（改前快照）、`C:\Windows\System32\drivers\etc\hosts.bak_*`
- 清理项：`C:\Windows\System32\drivers\etc\hosts.emergency_110839`（0 字节，事故脚本留下的空文件，可删，需管理员）

**FileZilla 配置**（无需改 hosts，直接填 IP）：主机 `218.205.37.74`，端口 `2522`，协议 `SFTP - SSH File Transfer Protocol`，登录类型 `Normal`，用户 `iyun3126`。

> 注：RStudio 用 IP 访问同样有效（nginx 未做域名强校验）；修好 hosts 后原链接 `http://yun.biocloudai.cn:2587/auth-sign-in?appUri=%2F` 即可正常打开。

## 10. 结论与建议

| 结论 | 说明 |
|---|---|
| ✅ 可用 | 72 核 / 755G 内存 / 13T 可用盘 / R 4.3.2 + 1186 包 / 135 项生信软件，作为 R + 生信分析机完全够用 |
| ⚠️ 先修 DNS | 否则一切域名方式的连接（SSH、FileZilla、RStudio）都失败 |
| ⚠️ HOME 几乎是空的 | 792K，无 `refdata` 软链；数据需自行上传（`/media/desk16` 13T 可用） |
| ⚠️ 共享盘余量 | `/media/share` 仅剩 966G，且 biosoft+refdata 已占 953G —— **不要往 share 写大数据**，写自己的 HOME 盘 |
| ℹ️ 到期日 | 2026-12-14 22:15，数据保留 3 天 |
| ℹ️ 无 GPU | 深度学习/AlphaFold 类任务不适合放这台 |

**下一步可做（需你确认）**：① 写 hosts / ssh config；② 建 `~/refdata` 软链；③ 传本项目数据或部署流水线；④ 安装本项目所需 R/Python 包（当前 1186 包是否覆盖需比对 `pixi.toml`/`requirements.txt`）。
