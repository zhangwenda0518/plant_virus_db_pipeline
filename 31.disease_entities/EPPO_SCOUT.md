# EPPO 病害实体取数 — SCOUT（实测）

日期 2026-11-03，全部为本机 curl 实测。

| 路径 | 结果 |
|---|---|
| `data.eppo.int/downloads/` | HTTP **404**（/download、/services、/docs 同 404）|
| 全量包猜测 URL（eppocodes.csv、EPPO_codes_2024.zip）| 全部 **404** |
| REST API `/gd/v2` | 需 `X-Api-Key`，仅 `/status` 公开，**不可直接用** |
| `gd.eppo.int/taxon/<CODE>` | **200**，服务端渲染，可用 |
| `/ajax/search?k=<CODE>&s=4&m=1&t=0` | **200 JSON**，返回该 code 全部名称，`p:true` 为 preferred |
| `/ajax/search?k=disease&s=1&m=3&t=0` | **200**，285 条名称 / 221 code / 47 个唯一 code |

## 关键更正

1. **不存在 `D0` 结尾的病害 code**：58 个以 "disease" 结尾的名称里，0 个 code 以 `D0` 结尾。病害实体用普通 code，如 `BSV000`=Banana streak disease、`CILV00`=Citrus leprosis disease。
2. `TYLCD0` 不存在：`/taxon/TYLCD0` → **404**，search → `[]`；`TYLCV0` 的 preferred name 是 *Begomovirus coheni*（病毒）。
3. 47 个候选 code 中，preferred name 以 "disease" 结尾的只有 **6** 个。

## 采用方案

逐个取 123 个病毒 code 的官方名称全集，再用病害名录做名称变换；只对命中项抓 `/taxon/<CODE>`、`/hosts` 补 URL 与寄主。限速 1.05 s/请求，UA 标明学术用途，429/5xx 退避重试 2 次。
