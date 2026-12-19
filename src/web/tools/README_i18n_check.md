# i18n audit — single-language check for new pages

`tools/i18n_check.py` loads pages in a real Chromium browser and reports
visible text that is still in the wrong language.

* **EN mode** — visible CJK in text, `title`, `placeholder`, `aria-label`,
  `alt`. This is a hard failure.
* **ZH mode** — visible English-only UI chrome (search, filter, download,
  submit, …). This is a review list; pass `--strict-zh` to make it fail.

Hidden nodes (`display:none`, `hidden`, `aria-hidden="true"`, zero-size) are
ignored by default, so hidden Chinese-only panels do not create false alarms.
`<option>` text is scanned even when its `<select>` is closed, and the checker
waits for `networkidle` before scanning so late-rendered trees/tables are covered.
The language toggle (`#pvdb-lang-btn`, `.pvdb-lang-toggle`) is always ignored.

## Quick start

```bash
# Full live audit (English leftovers)
python tools/i18n_check.py --base https://39.106.101.94

# Both directions, write JSON + Markdown
python tools/i18n_check.py --lang both --json i18n-report.json --md i18n-report.md

# Local static docs, fast
python -m http.server 8000 --directory docs
python tools/i18n_check.py --base http://127.0.0.1:8000 --quick

# A few pages only
python tools/i18n_check.py --pages /,/features/,/control/
```

On Git Bash, prefix with `MSYS_NO_PATHCONV=1` when passing paths that start
with `/`, otherwise MSYS rewrites `/` to a Windows path:

```bash
MSYS_NO_PATHCONV=1 python tools/i18n_check.py --pages /,/control/
```

Exit code: `1` when EN findings exist (or ZH findings with `--strict-zh`),
`0` otherwise. HTTP 4xx/5xx pages are reported as `SKIP`, not failures.

## How pages are discovered

1. `src/web/site/sitemap.xml` — every non-`/virus/` route is checked; `/virus/`
   profiles are sampled (`--max-virus`, default 5).
2. `EXTRA_PATHS` in `tools/i18n_check.py` — proxied Flask/Dash apps and auth
   pages that are not in the sitemap (`/serratus/`, `/sra/`, `/orfann/`,
   `/ncbisub/`, `/primers/`, `/pamirdb/`, `/explorer/`, `/vector/`,
   `/task-center/`, `/account/`, `/admin/`, …).

**New static page:** add it to `src/web/site/sitemap.xml` (or pass it via `--pages`);
no code change is needed.

**New proxied app:** append its route to `EXTRA_PATHS`.

## Fixing a finding

* Static text: add `data-i18n="English|中文"` (or `data-i18n-html`,
  `data-i18n-ph`, `data-i18n-title`, `data-i18n-aria`).
* Repeated UI vocabulary: add a pair to a `tools/i18n_vocab_*.py` file and
  rebuild `data/site/i18n_vocab.json`.
* Dynamic counts / labels: add a regex to `PATTERN_RULES` in `src/web/site/i18n.js`.
* Data values that are intentionally original-language (paper titles,
  Japanese/Chinese legal document names): add a regex to `--allow` instead of
  translating them.

Rebuild and deploy the vocabulary after editing `tools/i18n_vocab_*.py`:

```bash
python tools/build_i18n_vocab.py          # if present, or use the inline builder
gzip -9 -c data/site/i18n_vocab.json > data/site/i18n_vocab.json.gz
```

The live server has `gzip_static on`; **the `.gz` must be regenerated**, or
nginx keeps serving the old vocabulary.

## CI

`.github/workflows/i18n-check.yml` runs the checker against the local `src/web/site/`
tree on every push/PR. It installs Chromium, starts a local HTTP server, and
fails the job on EN findings. The pytest wrapper is
`tests/test_i18n_pages.py` (skips when Playwright is unavailable).

## ZH-mode allowlist

`DATA_ALLOW` in `tools/i18n_check.py` lists values that are data rather than
UI: URLs, emails, accessions, binomials, virus/viroid names, pure numbers,
and technical units such as `Run`. Add patterns there when a ZH finding is
legitimate source data.


## Current status (2026-12-07)

* EN mode: **110 pages, 0 findings** (sitemap non-virus routes + 5 virus
  profiles + all site-nav routes + viruspage modules + proxied apps /
  account pages). A 50-virus-profile sample also returned 0.
* ZH mode: main tool pages (`/`, `/control/`, `/features/`, `/sra/`,
  `/ncbisub/`, `/photos/`, `/diseases/dossier.html`, `/primers/`,
  `/pamirdb/`, `/regulatory/`, `/numbers.html`, `/compare/`, `/qpd/`) are
  clean. `/help/` documentation pages and data tables still report English
  column/protein/document names; those are data or a documentation
  translation pass, not mixed UI.


## Native controls

Browser-native pickers localize their chrome using the **browser UI language**,
not the page language. The checker flags visible:

* `input[type=file]`
* `input[type=date|time|datetime-local|month|week|color]`
* `video[controls]`, `audio[controls]`

Fix file inputs with `/lib/file-input-i18n.js`. Fix date filters with a plain
`YYYY-MM-DD` text input (`inputmode="numeric"` + `pattern`) or a custom
calendar that follows `pvdb_lang`; do not rely on the native date picker.

### Native file inputs

The browser localizes the built-in ``<input type="file">`` button (e.g.
“选择文件 / 未选择任何文件”) using the **browser UI language**, not the page
language. The checker flags any visible native file input in EN mode.

Fix: include ``/lib/file-input-i18n.js`` (hides the native control and adds a
language-aware “Choose file / 选择文件” button + filename label), or build a
custom picker with ``data-i18n`` labels. Pages already covered:
``/orfann/``, ``/ncbisub/``, ``/workflow/``.


## Precompressed cache trap

nginx serves `file.js.gz` / `file.js.br` whenever they exist (`gzip_static` /
`brotli_static`), even if `file.js` was updated later. After deploying a
static file that already has compressed siblings, run:

    python tools/refresh_precompressed.py --root docs

or on the server (without uploading anything):

    ssh root@host 'python3 -' --root /opt/.../docs < tools/refresh_precompressed.py

and `systemctl reload nginx`.

## English AI data (`*.en.json`)

`data/site/virus_ai_summaries/*.en.json` and
`data/site/virus_ai_guides/*.en.json` are generated from bilingual records and
can embed Chinese host/virus names and metadata. They are cleaned with:

    python tools/clean_en_ai_data.py --root data/site --write
    python tools/refresh_precompressed.py --root docs

Re-run both after regenerating English caches. The cleaner writes 0644 files
(nginx must be able to read them) and the audit now includes AI content.
