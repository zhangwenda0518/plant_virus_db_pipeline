**English** · [简体中文](CONTRIBUTING.zh-CN.md)

# Contributing to PVDP

## Report a documentation issue

Use [GitHub Issues](https://github.com/zhangwenda0518/plant_virus_db_pipeline/issues) for public documentation problems. Include the page, language, date or commit, expected behavior and what you saw. For counts, identify the collection and counting unit. Do not attach account details, private reports or unpublished material. Use a private maintainer channel for sensitive reports.

## Submit a change

1. Start a focused branch from main. Keep generated exports and unrelated edits out of your change.
2. Update both language editions. Use relative links for repository files. Keep screenshots free of personal information and label historical figures.
3. Check the committed tree with **python scripts/check_doc_links.py --rev HEAD --base origin/main**. This compares repository paths, not live pages or section anchors. Preview both editions on GitHub and test changed external links separately.
4. Open a pull request with scope, checks and any limitations. Include attribution for new assets and note any effect on historical references.

[Project](README.md) · [Maintenance](docs/MAINTENANCE.md) · [Reuse](publication/pvdp-release/RIGHTS.md)
