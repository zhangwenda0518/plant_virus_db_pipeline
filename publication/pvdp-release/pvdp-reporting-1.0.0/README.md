# PVDP Reporting Utilities 1.0.0

[简体中文](README.zh-CN.md) · [PVDP](https://plantvirusdb.top/)

Use the attached pvdp-reporting-1.0.0.zip, not the repository-wide source download. Extract it and run both commands in the extracted folder with Python 3.10 or later. No network, account or additional packages are required.

    python verify_saved.py
    python verify_pair.py

The first command verifies file digests and the saved download catalogue. Its status counts are historical, not live availability. The second recomputes paired changes and exact McNemar probabilities from aggregate QA counts. Neither evaluates model accuracy independently. The archived source URL is preserved for provenance.

Original code: MIT. Cite this version using CITATION.cff. No server, database snapshot, models or user submissions are included.
