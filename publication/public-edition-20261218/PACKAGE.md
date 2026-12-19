# PVDP | public metadata and documentation · 2026.12.18

Candidate tag: **pvdp-public-docs-2026.12.18** (not pushed). This is a review bundle for the public documentation, not a full PVDP software release or a release of the candidate data inventory.

## Reproduce

Unzip the archive, then run the following in the extracted directory using Python 3.10+ (standard library):

    python -B verify_saved.py

This checks the archived source and its summary without any network request. The 84 links belong to the check at 2026-12-17 18:25:25 UTC. A digest identifies a particular file, not its scientific correctness. Compare the archive SHA-256 against the external checksum before use; checksums are not signatures.

To check the current **public client edition** on the web instead, use:

    python -B scripts/public_clients.py --origin https://39.106.101.94

This inspects only declarations and file hashes. It does not execute downloaded clients. The no-argument mode requires the full source checkout; client bundles are excluded here. A later public release may no longer match this edition. The usage snapshot generator is included for source review; private job registries and operational settings are excluded. No raw user submissions or account details are included.

## Scope

The HTML files are excerpts with root-relative links, not a standalone web server. Visit [the saved check](https://39.106.101.94/help/saved-result.html), [maintenance history](https://39.106.101.94/help/releases.html), [statistics](https://39.106.101.94/statistics/), [client documentation](https://39.106.101.94/help/api.html#clients) and [agent privacy](https://39.106.101.94/help/agent-privacy.html) for the integrated experience. The saved catalogue predates the updated Skills documentation. The client manifest represents the newer edition; two different checks may have different digests.

Original code is governed by the included MIT LICENSE. This does not relicense external databases, files, images, literature, models or services. See [reuse terms](https://39.106.101.94/license.html).
