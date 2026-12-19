# ScanFold 2.0 在线服务（ECS）

## 地址

- 页面：http://39.106.101.94/scanfold/
- API：`POST http://39.106.101.94/api/scanfold`
- 健康检查：`GET http://39.106.101.94/api/scanfold/health`

## 架构

```
nginx :80  /api/scanfold  ->  127.0.0.1:8020 (uvicorn, 1 process)
                                  ├─ TF 2.15 SavedModel MeanMFE/StdDev（启动时加载一次）
                                  ├─ fold_worker.ProcessPoolExecutor(3)  # ViennaRNA 2.7.2
                                  └─ /opt/scanfold/cache  (sha256 -> json, LRU 2 GB)
```

- 代码：`/opt/scanfold/ScanFold2.0/`（service.py、fold_worker.py、ScanFoldScanFast.py、MeanMFE、StdDev）
- 环境：`/opt/scanfold/env`（Python 3.10.22、tensorflow 2.15.0、numpy<2、ViennaRNA 2.7.2、fastapi/uvicorn）
- systemd：`/etc/systemd/system/scanfold.service`（enabled，Nice=10，MemoryMax=4G）
- nginx：`/etc/nginx/conf.d/plant-virus.conf` 中新增 `location /api/scanfold`；改前备份 `plant-virus.conf.bak_scanfold_*`

## API

请求：
```json
{"seq":"ACGU...","name":"optional","w":120,"s":10,"r":100,"ed_all":true}
```
- `seq`：单条，20–30,000 nt，仅 ACGUN/T（T 自动转 U）
- `w` 60–300，`s` 1–50，`r` 10–200；窗口数 ≤4,000
- `ed_all=true`：全窗口算 ED/centroid（默认）

响应：`{id,label,len,params,windows:[[start,end,mfe,z,ed,seq,dbn]],elapsed,cached}`
- 同一 seq+参数命中缓存直接返回，`cached=true`

## 实测（ECS 4 核 / 14 GB）

| 输入 | 冷启动 | 缓存命中 |
|---|---|---|
| 2,766 nt（266 窗口，w120/s10，ED 全开） | **5.8 s** | 0.06–0.2 s |
| 24,205 nt（2,410 窗口，ED 全开） | **47.9 s** | 0.06 s |

- 限流：5 请求/分钟/IP；并发任务 1（async semaphore），其余排队
- 单任务超时 180 s；nginx proxy_read_timeout 300 s
- 服务 RSS ~359 MB；`/opt/scanfold` 2.0 GB；缓存上限 2 GB

## 运维

```bash
systemctl status scanfold
systemctl restart scanfold          # 重启后首个请求会多 3–5 s（模型加载）
journalctl -u scanfold -f
du -sh /opt/scanfold/cache          # 超 2 GB 自动按 mtime 清理
nginx -t && systemctl reload nginx
```

**不要**把 uvicorn `--workers` 调大：每个 worker 会各自加载 TF（约 350–500 MB）并抢 4 核 CPU。

## 限制

- 24 kb 默认 ED 全开约 48 s；页面会显示“长序列约 N s”。
- ED/centroid 为全窗口计算，与官方 2.0 逐位一致（已验证 266/266、2410/2410）。
- 24 kb 的 z<−2 覆盖 87.6%，2.0 的 ML z 在长序列上可能系统性偏负，页面会提示用 1.0/实验数据校准。

## 全库结果库与详情接口（2026-12-01）

- SQLite：`/opt/scanfold/scanfold.db`（112 MB）
  - `records`：6,639 条，含 acc/name/species/len/windows/zmin/n_z2/n_z4/cover_top5/mean_ed/z_p5/seq/z_json/mfe_json/ed_json
  - `regions`：53,728 个 top5% 稳定区，含 start/end/min_z/best_start/structure/seq
- 构建脚本：280 上 `~/scanfold_full/build_db.py`；DB 由 6,639 个 TSV + manifest + 全库 FASTA 生成
- API（FastAPI，GZip）：
  - `GET /api/scanfold/summary?q=&page=0&page_size=50`
  - `GET /api/scanfold/record/{acc}` → meta + z/mfe/ed 数组 + top5 regions + 代表结构/序列
- `/features/` 的“ScanFold 全库窗口扫描”表行可点击，详情包括：
  - z 轨道（−2/−4 参考线、top5 区域阴影）
  - top5 稳定区按钮（start–end、min z）
  - forna 2D 结构 + dot-bracket（按需动态加载 fornac）
- `/scanfold/` 仅保留在线运行工具，不再承载全库结果。
