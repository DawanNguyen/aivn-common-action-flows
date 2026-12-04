# Reuse Guide: `publish-pdf`

Reusable GitHub Actions workflow (`DawanNguyen/aivn-common-action-flows/.github/workflows/publish-pdf.yml@v1`) that builds validated LaTeX documents from your development branch (e.g. `master` or `main`) and saves the compiled `.pdf` files into `build/` on a target branch (default: `page`) for GitHub Pages—**without modifying existing HTML, CSS, JS, or previously published PDFs** on that branch.

## Workflow Graph

```mermaid
flowchart LR
    V["validate-latex<br/>(scan-files + build-folder + check-references)"] -->|"affected .tex / .tex folder"| P["publish-pdf"]
```

- **Single validation node (`validate-latex`):** Runs `detect-latex-changes` (guarding AI folders and detecting affected `.tex` folders), TeX Live compilation, and BibTeX DOI/URL checks (`check_references: true`) in one job, then uploads the compiled PDFs as an artifact — matching `publish-epub.yml` and `sync-overleaf.yml`.
- **Safety gate:** `publish-pdf` runs **only** after `validate-latex` succeeds with `should_build == 'true'` on `allowed_branch`.
- **Non-destructive sync:** Existing HTML, CSS, JS, and other PDFs on `target_branch` are preserved untouched; only newly built PDFs (and optionally `build/manifest.json`) are updated.

---

## Step-by-Step Setup in Your Repository

### 1. Check Repository Conventions
- Keep each LaTeX document's `*main*.tex` root file, `.tex` section files, and `.bib` files directly in the same folder (depth 1).
- Do not track `build/` on your development branch (`master`/`main`); add `build/` to `.gitignore` on the development branch.
- On your GitHub Pages branch (`page`), keep your HTML/CSS/JS site files at the root; CI will write compiled PDFs into `build/` (plus `build/manifest.json` when `generate_manifest: true`).

### 2. Add `.github/workflows/publish-pdf.yml`
Create `.github/workflows/publish-pdf.yml` in your repository (based on [templates/caller-publish-pdf.yml](../templates/caller-publish-pdf.yml)):

```yaml
name: publish-pdf

on:
  push:
    branches: [master]
  workflow_dispatch:
    inputs:
      project_name:
        description: "Defined project to build and publish (manual run only)"
        required: true
        type: choice
        options:
          - paper
      dry_run:
        description: "Build and stage PDFs without pushing to the target branch"
        required: false
        default: false
        type: boolean

permissions:
  contents: write

concurrency:
  group: publish-pdf-${{ github.ref }}
  cancel-in-progress: false

jobs:
  publish-pdf:
    name: publish-pdf
    if: github.ref == 'refs/heads/master'
    uses: DawanNguyen/aivn-common-action-flows/.github/workflows/publish-pdf.yml@v1
    with:
      build_folder: ${{ github.event_name == 'workflow_dispatch' && (inputs.project_name == 'paper' && 'docs/paper' || '') || '' }}
      target_branch: page
      allowed_branch: master
      export_root: build
      export_layout: mirror
      generate_manifest: true
      strict_warnings: true
      block_ai_folders: true
      check_references: true
      dry_run: ${{ github.event_name == 'workflow_dispatch' && inputs.dry_run || false }}
    secrets: inherit
```

> If your repository uses `main` as its default branch, replace `master` with `main` in `on.push.branches`, `jobs.publish-pdf.if`, and `with.allowed_branch`.

### 3. Protected `page` Branch Permissions
If `page` is a protected branch (via GitHub Rulesets or Branch Protection):
1. **Option A (default `GITHUB_TOKEN`):** Allow GitHub Actions (`contents: write`) to push to `page` (or add the GitHub Actions app to the ruleset bypass list if pull requests are required on `page`).
2. **Option B (optional `PUBLISH_PDF_TOKEN` secret):** If your ruleset blocks default `GITHUB_TOKEN` pushes, create a fine-grained PAT or GitHub App token with `Contents: Read and write` permission on the repo, store it as repository secret `PUBLISH_PDF_TOKEN`, and keep `secrets: inherit` on the caller job. The workflow automatically uses `PUBLISH_PDF_TOKEN` when present and falls back to `github.token` otherwise.

---

## Export Layouts (`export_layout`)

Given `export_root: build`, source branch `master`, and root file `docs/paper/main.tex`:

| `export_layout` | Output Path on `target_branch` | Best For |
| :--- | :--- | :--- |
| `mirror` *(default)* | `build/docs/paper/main.pdf` | Clean, stable GitHub Pages URLs |
| `flat` | `build/docs_paper@main.pdf` | Single flat `build/` directory without subfolders |
| `branch` | `build/master/docs_paper@main.pdf` | Multi-branch PDF previews (original preview style) |

---

## Using `build/manifest.json` on GitHub Pages

When `generate_manifest: true` (default), `actions/publish-pdf` scans all `*.pdf` files currently stored under `build/` on `target_branch` and writes `build/manifest.json`:

```json
{
  "export_root": "build",
  "target_branch": "page",
  "source_branch": "master",
  "source_sha": "0123456789abcdef...",
  "count": 2,
  "files": [
    {
      "path": "build/docs/notes/main.pdf",
      "relative_path": "docs/notes/main.pdf",
      "folder": "docs/notes",
      "filename": "main.pdf",
      "stem": "main",
      "size_bytes": 184231
    },
    {
      "path": "build/docs/paper/main.pdf",
      "relative_path": "docs/paper/main.pdf",
      "folder": "docs/paper",
      "filename": "main.pdf",
      "stem": "main",
      "size_bytes": 421904
    }
  ]
}
```

Example JavaScript snippet for your `page` branch `index.html`:

```js
fetch('./build/manifest.json')
  .then((res) => res.json())
  .then((manifest) => {
    const list = document.getElementById('pdf-list');
    for (const file of manifest.files) {
      const a = document.createElement('a');
      a.href = `./${file.path}`;
      a.textContent = file.relative_path;
      list.appendChild(a);
    }
  });
```

---

## Inputs & Secrets Reference

| Input | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `build_folder` | `string` | `""` | Project folder to build directly (manual run); leave empty on `push` to scan modified folders. |
| `target_branch` | `string` | `"page"` | Target branch where compiled PDFs are published. |
| `allowed_branch` | `string` | `"main"` | Source branch permitted to publish (strictly `main` or `master` only). |
| `export_root` | `string` | `"build"` | Target root folder inside `target_branch`. |
| `export_layout` | `string` | `"mirror"` | Output path layout: `mirror`, `flat`, or `branch`. |
| `generate_manifest` | `boolean` | `true` | Maintain `<export_root>/manifest.json` indexing all PDFs under `<export_root>/`. |
| `strict_warnings` | `boolean` | `true` | Fail on any remaining LaTeX/Biber warning or error. |
| `block_ai_folders` | `boolean` | `true` | Block personal AI folders during scanning. |
| `check_references` | `boolean` | `true` | Run BibTeX DOI/URL checks before publishing PDFs. |
| `texlive_image` | `string` | `"ghcr.io/xu-cheng/texlive-full:latest"` | TeX Live container image for compilation. |
| `dry_run` | `boolean` | `false` | Build and stage PDFs locally without pushing to `target_branch`. |

| Secret | Required | Description |
| :--- | :---: | :--- |
| `PUBLISH_PDF_TOKEN` | No | Optional PAT/App token if `target_branch` rulesets block default `GITHUB_TOKEN`. |

---

## Troubleshooting

- **Push rejected on protected `page` branch:** Check your branch ruleset/protection on `page` and either allow GitHub Actions bypass or configure the optional `PUBLISH_PDF_TOKEN` secret.
- **No commit made on `page`:** If the newly built PDF bytes are identical to what is already on `page` and `manifest.json` is unchanged, the action exits cleanly without creating an empty commit.
- **`target-branch` equals source branch error:** `target_branch` must differ from `allowed_branch` / current branch so compiled PDFs are never committed back onto your development branch.
