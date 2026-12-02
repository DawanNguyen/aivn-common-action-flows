# Reuse Guide: `publish-epub`

Reusable GitHub Actions workflow (`DawanNguyen/aivn-common-action-flows/.github/workflows/publish-epub.yml@v1`) that validates LaTeX folders on your development branch (`main` or `master`), converts them into theme-neutral **EPUB3** archives (with MathML equations and BibTeX citations), and saves them into `build/` on a target branch (default: `page` for GitHub Pages) **without modifying existing HTML, CSS, JS, PDFs, or `build/manifest.json`**.

## Workflow Graph

```mermaid
flowchart LR
    V["validate-latex<br/>(scan-files + build-folder + check-references)"] -->|"affected .tex / .tex folder"| P["publish-epub<br/>(build-epub + publish-epub)"]
```

- **Single validation node (`validate-latex`):** Runs `detect-latex-changes` (guarding AI folders and detecting affected `.tex` folders), optional TeX Live compilation (`validate_latex: true`), and BibTeX DOI/URL checks (`check_references: true`) in one job — matching `sync-overleaf.yml`.
- **Single build & publish node (`publish-epub`):** Runs on plain `ubuntu-latest` only when `validate-latex` succeeds with `should_build == 'true'`. Converts affected folders into theme-neutral EPUB3 archives (Pandoc `--mathml`, `--citeproc`, transparent CSS) and immediately publishes them to `target_branch` without artifact upload/download overhead.
- **Non-destructive sync:** Existing site files, compiled PDFs, and `build/manifest.json` on `target_branch` are preserved untouched; EPUBs are indexed separately in `build/epub-manifest.json`.

---

## Step-by-Step Setup in Your Repository

### 1. Check Repository Conventions
- Keep each LaTeX document's `*main*.tex` root file, `.tex` section files, and `.bib` files directly in the same folder (depth 1).
- Do not track `build/` on your development branch (`master`/`main`); add `build/`, `.ci-artifacts/`, and `.ci-publish-epub-repo/` to `.gitignore`.
- On your GitHub Pages branch (`page`), keep your HTML/CSS/JS site files at the root; CI writes compiled `.epub` files into `build/` and indexes them in `build/epub-manifest.json`.

### 2. Add `.github/workflows/publish-epub.yml`
Create `.github/workflows/publish-epub.yml` in your repository (based on [templates/caller-publish-epub.yml](../templates/caller-publish-epub.yml)):

```yaml
name: publish-epub

on:
  workflow_dispatch:
    inputs:
      project_name:
        description: "Project folder to build and publish as EPUB to `page` (master branch only)"
        required: true
        type: choice
        options:
          - paper
      dry_run:
        description: "Build and stage EPUBs without pushing to the `page` branch"
        required: false
        default: false
        type: boolean

permissions:
  contents: write

concurrency:
  group: publish-epub-${{ inputs.project_name }}
  cancel-in-progress: false

jobs:
  publish-epub:
    name: publish-epub
    if: github.ref == 'refs/heads/master'
    uses: DawanNguyen/aivn-common-action-flows/.github/workflows/publish-epub.yml@v1
    with:
      build_folder: ${{ inputs.project_name == 'paper' && 'docs/paper' || '' }}
      target_branch: page
      allowed_branch: master
      export_root: build
      export_layout: mirror
      generate_manifest: true
      manifest_filename: epub-manifest.json
      validate_latex: true
      strict_warnings: true
      block_ai_folders: true
      check_references: true
      math_mode: mathml
      dry_run: ${{ inputs.dry_run }}
    secrets: inherit
```

> If your repository uses `main` as its default branch, replace `master` with `main` in `jobs.publish-epub.if` and `with.allowed_branch`.

### 3. Protected `page` Branch Permissions
If `page` is protected by GitHub Rulesets or Branch Protection:
1. **Option A (default `GITHUB_TOKEN`):** Allow GitHub Actions (`contents: write`) or add GitHub Actions to the ruleset bypass list.
2. **Option B (optional `PUBLISH_EPUB_TOKEN` secret):** Store a fine-grained PAT or GitHub App token with `Contents: Read and write` as `PUBLISH_EPUB_TOKEN` and keep `secrets: inherit` on the caller job.

---

## Using `build/epub-manifest.json` on GitHub Pages

When `generate_manifest: true` (default), `actions/publish-epub` scans all `*.epub` files under `build/` on `target_branch`, extracts basic OPF metadata (`title`, `authors`, `lang`, `chapter_count`), and writes `build/epub-manifest.json`:

```json
{
  "format": "epub",
  "export_root": "build",
  "target_branch": "page",
  "source_branch": "master",
  "source_sha": "0123456789abcdef...",
  "count": 1,
  "files": [
    {
      "path": "build/docs/QML-Basic/main.epub",
      "relative_path": "docs/QML-Basic/main.epub",
      "folder": "docs/QML-Basic",
      "filename": "main.epub",
      "stem": "main",
      "format": "epub",
      "size_bytes": 184231,
      "title": "Introduction to Quantum Machine Learning",
      "authors": "Phat-Dat To",
      "lang": "vi",
      "chapter_count": 8
    }
  ]
}
```

Because `publish-epub` writes `build/epub-manifest.json` while `publish-pdf` writes `build/manifest.json`, both workflows can run independently on the same `page` branch without overwriting each other's index.

---

## Inputs & Secrets Reference

| Input | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `build_folder` | `string` | `""` | Project folder to build directly (manual run); leave empty on `push` to scan modified folders. |
| `target_branch` | `string` | `"page"` | Target branch where compiled EPUBs are published. |
| `allowed_branch` | `string` | `"main"` | Source branch permitted to publish (strictly `main` or `master` only). |
| `export_root` | `string` | `"build"` | Target root folder inside `target_branch`. |
| `export_layout` | `string` | `"mirror"` | Output path layout: `mirror`, `flat`, or `branch`. |
| `generate_manifest` | `boolean` | `true` | Maintain `<export_root>/<manifest_filename>` indexing all EPUBs under `<export_root>/`. |
| `manifest_filename` | `string` | `"epub-manifest.json"` | Manifest filename inside `export_root`. |
| `validate_latex` | `boolean` | `true` | Compile the LaTeX project with TeX Live inside `validate-latex` before EPUB conversion. |
| `strict_warnings` | `boolean` | `true` | Fail TeX Live validation on remaining LaTeX/Biber warnings or errors. |
| `block_ai_folders` | `boolean` | `true` | Block personal AI folders during scanning. |
| `check_references` | `boolean` | `true` | Run BibTeX DOI/URL checks before EPUB conversion. |
| `math_mode` | `string` | `"mathml"` | Math rendering mode in EPUB3: `mathml`, `webtex`, or `plain`. |
| `texlive_image` | `string` | `"ghcr.io/xu-cheng/texlive-full:latest"` | TeX Live container image for validation. |
| `dry_run` | `boolean` | `false` | Build and stage EPUBs locally without pushing to `target_branch`. |

| Secret | Required | Description |
| :--- | :---: | :--- |
| `PUBLISH_EPUB_TOKEN` | No | Optional PAT/App token if `target_branch` rulesets block default `GITHUB_TOKEN`. |
