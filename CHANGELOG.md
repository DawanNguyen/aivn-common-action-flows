# Changelog

## [Unreleased]

## [1.6.1] - 2026-12-09

### Fixed
- Fixed Git ownership errors in containerized LaTeX change detection and cleanup by trusting the resolved checkout path for each Git command.

## [1.6.0] - 2026-12-05

### Changed
- Expanded the `canh-sat-chinh-ta` AI-slop rules with leftover chat text and placeholders (`P0`), inflated significance, newer vocabulary, avoidance of `is` and `has`, unnamed authority, more negative contrasts, trailing `-ing` comments, challenges-then-hope endings, a citation check pointer, more Vietnamese phrases, and exceptions for correct technical terms.
- `canh-sat-chinh-ta` now reports semicolons and colons in document text as non-failing `Warning (punctuation)` findings, and keeps suggested fixes in the language of the original text.
- Updated `pr-summary` `Change Log` table format in `actions/run-gemini-review` to embed direct commit links in the `Commit` column, replace `Event` with `Commit Date` (`YYYY/MM/DD HH:mm` in local timezone, defaulting to `Asia/Ho_Chi_Minh` with configurable `timezone` input), and sort commits with the latest commit first.
- `CONTRIBUTING.md` now states that commits and pull request descriptions carry no AI attribution.

## [1.5.1] - 2026-12-05

### Fixed
- Auto-detect SHA-256 Git repositories (64-character `github.sha`) and export `GIT_DEFAULT_HASH=sha256` before `actions/checkout@v5` in `pr-summary.yml`, `canh-sat-chinh-ta.yml`, `auto-pr-summary.yml`, and `auto-canh-sat-chinh-ta.yml` so PR review checkouts succeed on SHA-256 repositories.

## [1.5.0] - 2026-12-05

### Fixed
- Omitted explicit `ref: ${{ ...checkout_ref }}` on `actions/checkout@v5` steps in `validate-latex.yml` and `publish-pdf.yml` so `actions/checkout@v5` uses `github.ref` + `github.sha` natively instead of misclassifying 64-character SHA-256 commit hashes as branch/tag names.
- Auto-detect SHA-256 Git repositories (64-character `github.sha`) and configure `GIT_DEFAULT_HASH=sha256` before `actions/checkout@v5` across `validate-latex.yml`, `publish-pdf.yml`, and `sync-overleaf.yml`, resolving `mismatched algorithms: client sha1; server sha256` failures.
- Added SHA-256 object-format support in `actions/publish-pdf` (`git init --object-format=...`) and 64-character zero-SHA detection in `actions/detect-latex-changes`, while keeping `actions/sync-overleaf` isolated on SHA-1 for Overleaf remotes.

### Changed
- Consolidated `.github/workflows/publish-pdf.yml` into a 2-node DAG (`validate-latex` → `publish-pdf`), combining `scan-files`, `build-folder`, and `check-references` into `validate-latex` (matching `publish-epub.yml` and `sync-overleaf.yml`).
- Consolidated `.github/workflows/publish-epub.yml` into a 2-node DAG (`validate-latex` → `publish-epub`), combining `scan-files`, `build-folder`, and `check-references` into `validate-latex` (matching `sync-overleaf.yml`) and folding `build-epub` directly into `publish-epub`.
- Enforced strict `main` / `master`-only source branch policy across both `publish-pdf` and `sync-overleaf` workflows, composite actions, and `test-sync-overleaf.yml` (rejecting empty or non-`main`/`master` values for `allowed_branch`).
- Standardized job/node names across `validate-latex.yml`, `test-samples.yml`, and caller templates to kebab-case `action-name` format (`scan-files`, `build-folder`, `check-references`, `validate-latex`, `sync-overleaf`, `cleanup-merged-branch`), enforced by `tests/test_workflows.py`.
- Streamlined `validate-latex.yml`, `ci.yml`, `test-samples.yml`, and `templates/caller-validate-latex.yml` by removing the separate `Build Standalone` job and `target_tex_files` input so changes to `.tex` files or immediate `.tex` folders go directly from `Scan Files` to `Build Whole Folder` → `Check References`, eliminating duplicate TeX Live container runtime.

### Added
- Reusable `pr-summary` workflow (`.github/workflows/pr-summary.yml`), dogfood workflow (`.github/workflows/auto-pr-summary.yml`), caller template (`templates/caller-pr-summary.yml`), and guide (`docs/pr-summary.md`) using **Gemini 3.5 Flash-Lite** on PR creation and subsequent `synchronize` pushes (whole-PR summary updated in place plus incremental per-commit `Change Log` tracking via `/compare/{before}...{after}`, never running before a PR is created), with built-in `ai-summary-rules.md` (`templates/ai-summary-rules.md` override).
- Separate reusable `canh-sat-chinh-ta` workflow (`.github/workflows/canh-sat-chinh-ta.yml`), dogfood workflow (`.github/workflows/auto-canh-sat-chinh-ta.yml`), caller template (`templates/caller-canh-sat-chinh-ta.yml`), guide (`docs/canh-sat-chinh-ta.md`), and bilingual EN/VI AI-slop & grammar rules (`docs/ai-slop-rules.md`, synced to `actions/run-gemini-review/ai-slop-rules.md`) using **Gemini 4 Hydrogen** (`@CanhSatChinhTa` / `/canh-sat-chinh-ta`) strictly when invoked by an authorized user.
- Composite actions (`actions/route-pr-review`, `actions/run-gemini-review`) and unit/workflow tests (`tests/test_route_pr_review.py`, `tests/test_run_gemini_review.py`, `tests/test_workflows.py`).
- Reusable `publish-epub` workflow (`.github/workflows/publish-epub.yml`), composite actions (`actions/build-epub`, `actions/publish-epub`), caller template (`templates/caller-publish-epub.yml`), reuse guide (`docs/publish-epub.md`), and unit tests (`tests/test_build_epub.py`, `tests/test_publish_epub.py`) to convert validated LaTeX folders into theme-neutral EPUB3 archives (with MathML, BibTeX `--citeproc`, and AIVN macro preprocessing) and publish them alongside `build/epub-manifest.json` without modifying existing site files or PDFs.
- Reusable `publish-pdf` workflow (`.github/workflows/publish-pdf.yml`) and composite action (`actions/publish-pdf`) to compile validated LaTeX folders from `allowed_branch` (e.g. `master` or `main`) and push built PDFs into `<export_root>/` (default: `build/`) on a target branch (default: `page` for GitHub Pages) while preserving all existing HTML/CSS/JS and previously published PDFs, with optional `build/manifest.json` generation, `dry_run` mode, and optional `PUBLISH_PDF_TOKEN` secret fallback.
- Configurable `export-layout` input (`branch`, `mirror`, `flat`) in `actions/build-latex` (default `branch` for full backwards compatibility with existing `@v1` callers).
- Caller template (`templates/caller-publish-pdf.yml`), reuse guide (`docs/publish-pdf.md`), and unit/workflow tests (`tests/test_publish_pdf.py`).
- Reusable `cleanup-merged-branch` workflow (`.github/workflows/cleanup-merged-branch.yml`) and composite action (`actions/delete-merged-branch`) to automatically delete a PR's dev branch after merge into `main`, with guards for unmerged PRs, fork PRs, protected branch patterns, optional allowed prefixes, dry-run mode, and idempotent already-deleted handling.
- Dogfood cleanup workflow (`.github/workflows/auto-cleanup-merged-branch.yml`), caller template (`templates/caller-cleanup-merged-branch.yml`), reuse guide (`docs/cleanup-merged-branch.md`), and unit/workflow tests (`tests/test_delete_merged_branch.py`).

## [1.0.0] - 2026-11-30

### Added
- Reusable `validate-latex` workflow (`.github/workflows/validate-latex.yml`) with sequential 4-node read-only DAG (`Scan Files` → `Build Standalone` → `Build Whole Folder` → `Check References`) supporting validation on any branch (modified folders on `push`, chosen defined project on manual run).
- Reusable `sync-overleaf` workflow (`.github/workflows/sync-overleaf.yml`) enforcing `main`-only deploys, running `validate-latex` first, and syncing self-contained bundles to Overleaf using project IDs from GitHub Secrets.
- Composite actions:
  - `actions/detect-latex-changes`: strict `.tex` / immediate `.tex`-folder change detection, `*main*.tex` validation, and personal AI-folder push guard.
  - `actions/build-latex`: standalone `.tex` checks (with auto-wrapped parent preamble for fragments), full-folder compilation checks, strict LaTeX/Biber warning & error checks, optional PDF export, and cleanup.
  - `actions/check-references`: audits `.bib` entries for `doi`/`url` presence, verifies DOI/URL existence and accessibility, summarizes counts, and fails on missing or inaccessible references.
  - `actions/sync-overleaf`: Overleaf Git bundler/syncer (with `shared/latex` bundling, `main`-branch guard, and secret redaction).
- Caller workflow templates (`templates/caller-validate-latex.yml`, `templates/caller-sync-overleaf.yml`), AI `.gitignore` snippet (`templates/gitignore-ai-folders.txt`), documentation, and unit test suite (`tests/`).
