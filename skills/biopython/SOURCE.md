# biopython (PVDP runtime edition) — provenance

- Upstream: https://github.com/K-Dense-AI/scientific-agent-skills/tree/157fc7be3a4b6784821be0b58fa19d69b26990e0/skills/biopython
- Pinned commit: `157fc7be3a4b6784821be0b58fa19d69b26990e0`
- Upstream skill: `biopython` v1.5 (metadata), targets Biopython 1.88 / Python 3.13; author K-Dense Inc.
- License: Biopython License Agreement (as declared in upstream front matter). Citation for the upstream library:
  Kassis, T., Agarwal, V., He, Y., Patel, D., & Brueckner, A. M. (2026). Scientific Agent
  Skills: A Library of Procedural Knowledge for Research Agents. arXiv:2609.00065.
  https://doi.org/10.48550/arXiv.2609.00065

## What is installed where

| File | Source | Notes |
|---|---|---|
| `SKILL.md` | PVDP adaptation of upstream `SKILL.md` | Loaded by PVDP Agent (`load_builtin_skills`, `<repo>/skills/<name>/SKILL.md`). Front matter simplified to the flat `key: value` form the PVDP parser reads; `allowed-tools: Read Write Edit Bash` and nested `metadata` were dropped because the PVDP chat runtime has no Python/Bash executor, and `keywords` / `version` were added for PVDP selection and inventory. Body condensed from 16,209 to 5,350 characters to fit inside `MAX_INJECT_PER_SKILL` (5,600) so the whole skill is injected without truncation, and given PVDP scope rules (PVDP tools first for real records; write runnable user-side code; never claim execution). Technical content follows upstream 1.5 / Biopython 1.88. |
| `UPSTREAM_SKILL.md` | Upstream `SKILL.md` at the pinned commit, byte-for-byte | Kept for maintainers / future re-adaptation; not read by the runtime. |
| `references/*.md` | Upstream `references/*.md` at the pinned commit, byte-for-byte | Upstream depth (sequence_io, alignment, databases, blast, phylogenetics, structure, advanced, review). The chat runtime has no filesystem reader, so these are not injected; they are the authoritative source when revising `SKILL.md`. |

## SHA-256

| File | Bytes | SHA-256 |
|---|---|---|
| `SKILL.md` (PVDP runtime edition) | 5932 | `94ed8cecefb23b82f2fdd97672b89b9fdee7767b30c902fea6e63921fbec0379` |
| `UPSTREAM_SKILL.md` | 17223 | `b617561b38a2e3ecc8f8cf3dd8bb0307ac1aaf4d67e6e0432b0c248bc4382245` |
| `references/advanced.md` | 16115 | `b023aa7df32c4c5f8db621929e23dde64ae0ef77169cbfdefdf479068c0001a8` |
| `references/alignment.md` | 9957 | `99668ee8cf0314f655149a8383f931d51ec039dea566a51219f7f37b02ef6bd4` |
| `references/blast.md` | 14077 | `487953c8120658887de77fe794cc07881b0a223f68e29b4575ec317995fa7151` |
| `references/databases.md` | 13802 | `87dcee5bb51eff9959c313b6680aebf7ff064155599bbb03630325148809bb50` |
| `references/phylogenetics.md` | 15174 | `c0129d6636b7628a512f5338e2afc0101561377210467d17c47008115d851ac6` |
| `references/review.md` | 6322 | `a44292d82f9ec99f1b232a835275e694275709b928e297ed9cc24ed1dbc2f139` |
| `references/sequence_io.md` | 8215 | `cb858b46c28873e5b681b54eba37cbf919dc9febe7d282ca3aeafafe3603c514` |
| `references/structure.md` | 13432 | `c5805632d9bd56cc933374a932a3669444329b135ba275216492659d5420da2e` |

Upstream blobs were fetched through the GitHub contents API at the pinned commit and verified against the API-reported git blob SHA-1 before being written here.
