# VHIRPrimerLab browser build (upstream mirror)

This directory is a byte-for-byte mirror of the published VHIRPrimerLab web app,
served here for convenience:

- Upstream repository: <https://github.com/ValldHebron-Bioinformatics/VHIRPrimerLab>
- Mirrored build: <https://valldhebron-bioinformatics.github.io/VHIRPrimerLab/app/>
- Snapshot: upstream commit `737bd84` (site build dated 2026-11-19)
- License: **GPL-3.0-or-later** — see `LICENSE` in this directory
- Modifications: **none**. Every file under this directory is copied unmodified
  from the published build.

Source code is available in the upstream repository above; build instructions
are in its README and `tools/` directory. The GPL-3.0 license applies to this
mirrored application.

The PlantVirusDB server-side integration at `/primers/vhir` is a separate,
original implementation that calls the VHIRPrimerLab command line as an
external program; it is not part of this GPL build.
