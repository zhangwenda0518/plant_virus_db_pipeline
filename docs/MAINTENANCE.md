**English** · [简体中文](MAINTENANCE.zh-CN.md)

# Versions and maintenance

| Surface | What identifies a version |
| --- | --- |
| Website | URL and date of access. Screenshots illustrate an interface, not current totals. |
| Repository | Git tag or commit. The five layers are indexed in the [source guide](../src/README.md) and [data guide](../data/README.md). |
| Clients | Download edition and checksum. Features in development may be absent in a public package. |
| Data | Collection name, counting unit and edition. A documentation release is not a frozen database. |

## Compatibility

Check historical paths against the [migration map](MODULE_MAP.md). Treat renamed paths and historical totals as edition-specific. A clean checkout contains only tracked files; local links and independent datasets are not guaranteed. Do not infer ongoing support or a fixed update interval from a past release.

## Review before publishing

Check both languages, links, attribution and the package inventory. Keep old release assets unchanged. Publish corrections in the release notes and cite the corrected edition. Record an archive DOI only after the archive confirms it. Distinguish documentation, software and data identifiers.

[Releases](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases) · [Contribution guide](../CONTRIBUTING.md)

## Link audit scope

The checker reads all tracked Markdown. The first migration review found 8,864 unresolved references inside imported text and two unbundled PDFs cited by the upstream DeepPoW manual. These are not public website failure counts. Preserve the original sources. CI compares new unresolved occurrences by file and destination without excluding directories. Test external URLs, fragment anchors and dynamic routes separately.
