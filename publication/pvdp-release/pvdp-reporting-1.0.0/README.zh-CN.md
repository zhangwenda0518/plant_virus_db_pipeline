# PVDP 报告核验工具 1.0.0

[English](README.md) · [平台首页](https://plantvirusdb.top/)

请下载发行附件 pvdp-reporting-1.0.0.zip，而非仓库全量源码。解压后进入工具目录，使用 Python 3.10 或更高版本运行，无需联网、账号或额外依赖。

    python verify_saved.py
    python verify_pair.py

第一条命令核对文件摘要及归档下载目录。状态统计仅代表当时的记录，不反映当前可用性。第二条命令依据问答汇总表复算配对变化与 McNemar 精确检验概率。两项核验均不等同于独立的模型准确性评价。归档中的历史来源地址原样保留。

原创代码采用 MIT 许可。引用请见 CITATION.cff。本包不含服务器、数据库快照、模型或用户提交内容。
