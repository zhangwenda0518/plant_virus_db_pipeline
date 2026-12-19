# PVDP public reporting utilities · 2026.12.18

This release candidate covers the **attached reporting utilities only**. It is not a release of the complete server, data inventory, analysis software or private evaluation records. The repository's automatic source archive at the selected base commit is not the deployed web build. Use the attached ZIP for this edition.

The package contains the paired QA counts in CSV and JSON, a standard-library Python verifier, the archived download catalogue and its summary, and the public documentation utilities. The historical catalogue predates the latest client documentation. Extract the ZIP and run **python verify_pair.py** and **python verify_saved.py** from the extracted directory (Python 3.10 or newer). These checks reproduce aggregate arithmetic and file checksums, not model inference, grading or biological validity. No account or third-party package is required for these checks.

[Completed evaluation](https://39.106.101.94/help/qa-study.html) · [Counting rules](https://39.106.101.94/help/releases.html) · [Reuse terms](https://39.106.101.94/license.html)

The MIT license in the ZIP applies to original software; it does not relicense third-party resources. The dated data inventory remains under review.
