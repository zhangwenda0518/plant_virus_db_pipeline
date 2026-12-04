# 边界差异诊断（全库 20,631 CDS）

CDS 总数 20631

## 错误类型分布

| 类型 | 基线 | 纠正后 |
|---|---:|---:|
| exact | 55.6% (11461) | 65.1% (13424) |
| start_only | 14.0% (2889) | 6.7% (1379) |
| stop_only | 4.0% (820) | 2.2% (461) |
| both | 19.6% (4042) | 19.5% (4014) |
| missed | 6.9% (1419) | 6.6% (1353) |

## 基线 → 纠正后（转移）

| 基线 | 纠正后 | CDS |
|---|---|---:|---:|
| both | both | 3906 |
| start_only | exact | 1842 |
| missed | missed | 1338 |
| start_only | start_only | 1044 |
| stop_only | exact | 404 |
| stop_only | stop_only | 342 |
| exact | start_only | 269 |
| both | stop_only | 97 |
| stop_only | both | 73 |
| missed | start_only | 36 |
| missed | both | 33 |
| both | start_only | 30 |
| exact | stop_only | 11 |
| missed | stop_only | 11 |
| both | missed | 9 |
| exact | missed | 4 |
| start_only | both | 2 |
| missed | exact | 1 |
| stop_only | missed | 1 |
| start_only | missed | 1 |

## 纠正后仍非 exact 的归因

| 科 | 非exact | 无同源 | frag(q<<s) | match | poly(q>>s) |
|---|---:|---:|---:|---:|---:|
| **ALL** | 7207 | 696 | 186 | 6304 | 21 |
| Alphaflexiviridae | 157 | 18 | 1 | 137 | 1 |
| Alphasatellitidae | 53 | 27 | 2 | 19 | 5 |
| Amalgaviridae | 97 | 0 | 1 | 96 | 0 |
| Amesuviridae | 6 | 3 | 0 | 3 | 0 |
| Aspiviridae | 5 | 1 | 0 | 4 | 0 |
| Benyviridae | 17 | 2 | 1 | 14 | 0 |
| Betaflexiviridae | 410 | 78 | 7 | 325 | 0 |
| Botourmiaviridae | 17 | 0 | 0 | 17 | 0 |
| Bromoviridae | 52 | 0 | 1 | 51 | 0 |
| Caulimoviridae | 166 | 9 | 0 | 157 | 0 |
| Closteroviridae | 242 | 74 | 2 | 165 | 1 |
| Endornaviridae | 16 | 0 | 0 | 16 | 0 |
| Fimoviridae | 13 | 0 | 0 | 13 | 0 |
| Fusagraviridae | 2 | 1 | 0 | 1 | 0 |
| Geminiviridae | 3891 | 366 | 50 | 3473 | 2 |
| Geplanaviridae | 6 | 1 | 0 | 5 | 0 |
| Kitaviridae | 31 | 9 | 0 | 22 | 0 |
| Konkoviridae | 4 | 2 | 0 | 2 | 0 |
| Metaxyviridae | 3 | 3 | 0 | 0 | 0 |
| Nanoviridae | 11 | 4 | 0 | 5 | 2 |
| Orthototiviridae | 15 | 1 | 2 | 8 | 4 |
| Pamosaviridae | 2 | 2 | 0 | 0 | 0 |
| Partitiviridae | 42 | 0 | 0 | 42 | 0 |
| Phenuiviridae | 10 | 1 | 0 | 9 | 0 |
| Potyviridae | 329 | 1 | 2 | 326 | 0 |
| Rhabdoviridae | 124 | 23 | 1 | 100 | 0 |
| Secoviridae | 93 | 1 | 0 | 91 | 1 |
| Sedoreoviridae | 2 | 0 | 0 | 2 | 0 |
| Solemoviridae | 699 | 22 | 43 | 633 | 1 |
| Spinareoviridae | 16 | 1 | 0 | 15 | 0 |
| Tolecusatellitidae | 14 | 7 | 0 | 7 | 0 |
| Tombusviridae | 437 | 32 | 59 | 342 | 4 |
| Tonesaviridae | 3 | 3 | 0 | 0 | 0 |
| Tospoviridae | 7 | 1 | 0 | 6 | 0 |
| Tymoviridae | 87 | 0 | 3 | 84 | 0 |
| Virgaviridae | 128 | 3 | 11 | 114 | 0 |

## 低分科：纠正后类型分布

| 科 | CDS | exact | start_only | stop_only | both | missed |
|---|---:|---:|---:|---:|---:|---:|
| Amalgaviridae | 184 | 47.3% | 50.5% | 0.5% | 1.6% | 0.0% |
| Betaflexiviridae | 1424 | 71.2% | 5.6% | 0.5% | 5.5% | 17.1% |
| Geminiviridae | 8515 | 54.3% | 2.0% | 1.8% | 35.8% | 6.1% |
| Potyviridae | 704 | 53.3% | 23.3% | 1.3% | 22.0% | 0.1% |
| Solemoviridae | 1095 | 36.2% | 19.6% | 9.4% | 23.0% | 11.8% |
| Tombusviridae | 929 | 53.0% | 22.6% | 1.1% | 13.2% | 10.1% |
