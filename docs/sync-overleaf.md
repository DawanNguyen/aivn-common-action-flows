# Reuse Guide: `sync-overleaf`

Reusable GitHub Actions workflow (`DawanNguyen/aivn-common-action-flows/.github/workflows/sync-overleaf.yml@v1`) that validates a LaTeX project on **`main`** (`validate-latex`) and syncs its clean source bundle to Overleaf via Git.

## Workflow Graph

```mermaid
flowchart LR
    B["validate-latex (scan + build + references)"] -->|"success (main branch only)"| S["sync-to-overleaf (master)"]
```

- **2-node graph:** All validation steps (`detect-latex-changes` → `build-latex` → `check-references`) run inside a single `validate-latex` node (sharing one TeX Live container), followed by `sync-to-overleaf`.
- **Strict `main`/`master`-only policy:** Both jobs and `actions/sync-overleaf` enforce that deployments run strictly on `main` or `master` matching `inputs.allowed_branch` (default: `main`). Running from any dev branch or configuring a non-`main`/`master` branch is blocked immediately.
- **Safety gate:** `sync-to-overleaf` runs **only** after `validate-latex` passes completely.

---

## Step-by-Step Setup in Your Repository

### 1. Gather Overleaf Credentials
1. **Overleaf Git Token:** In Overleaf, go to **Account Settings → Git Integration** and generate a Git authentication token.
2. **Overleaf Project ID:** Open your target Overleaf project in the browser and copy the 24-character ID from the URL:
   `https://www.overleaf.com/project/<OVERLEAF_PROJECT_ID>`

### 2. Store Secrets in GitHub Actions
In your target GitHub repository, open **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret Name | Value |
| :--- | :--- |
| `OVERLEAF_GIT_TOKEN` | Your Overleaf Git authentication token |
| `OVERLEAF_PROJECT_ID_CONTINUAL_LEARNING` | Overleaf Project ID for `continual-learning` (add one secret per project) |

> **Security:** Project names are defined in code; actual Overleaf Project IDs and tokens stay strictly in GitHub Secrets, are masked via `::add-mask::`, and are redacted from any Git error output.

### 3. Add `.github/workflows/sync-overleaf.yml`
Create `.github/workflows/sync-overleaf.yml` in your repository (based on [templates/caller-sync-overleaf.yml](../templates/caller-sync-overleaf.yml)):

```yaml
name: sync-overleaf

on:
  workflow_dispatch:
    inputs:
      project_name:
        description: "Project to build and sync to Overleaf"
        required: true
        type: choice
        options:
          - continual-learning
      dry_run:
        description: "Validate and stage Overleaf bundle without pushing to Overleaf"
        required: false
        default: false
        type: boolean

concurrency:
  group: sync-overleaf-${{ inputs.project_name }}
  cancel-in-progress: false

jobs:
  sync-overleaf:
    if: github.ref == 'refs/heads/main'
    uses: DawanNguyen/aivn-common-action-flows/.github/workflows/sync-overleaf.yml@v1
    with:
      project_name: ${{ inputs.project_name }}
      build_folder: ${{ inputs.project_name == 'continual-learning' && 'topics/continual-learning/latex' || '' }}
      project_id_secret: ${{ inputs.project_name == 'continual-learning' && 'OVERLEAF_PROJECT_ID_CONTINUAL_LEARNING' || '' }}
      shared_latex_dir: shared/latex
      allowed_branch: main
      strict_warnings: true
      block_ai_folders: true
      check_references: true
      dry_run: ${{ inputs.dry_run }}
    secrets: inherit
```

#### Adding Multiple Projects
1. Add the new project's secret in GitHub Secrets (e.g. `OVERLEAF_PROJECT_ID_KNOWLEDGE_DISTILLATION`).
2. Add the project name under `inputs.project_name.options` and update the `build_folder` and `project_id_secret` mappings:

```yaml
      build_folder: >-
        ${{ inputs.project_name == 'continual-learning' && 'topics/continual-learning/latex' ||
            inputs.project_name == 'knowledge-distillation' && 'topics/knowledge-distillation/latex' || '' }}
      project_id_secret: >-
        ${{ inputs.project_name == 'continual-learning' && 'OVERLEAF_PROJECT_ID_CONTINUAL_LEARNING' ||
            inputs.project_name == 'knowledge-distillation' && 'OVERLEAF_PROJECT_ID_KNOWLEDGE_DISTILLATION' || '' }}
```

---

## How to Run

1. Merge your changes into **`main`** first (deployments from dev branches are blocked).
2. Open **Actions → sync-overleaf → Run workflow**.
3. Ensure **Use workflow from** is set to **`Branch: main`**.
4. Choose `project_name` from the dropdown.
5. *(Recommended first run)* Check `dry_run: true` to verify validation and Overleaf bundle staging without pushing; then run with `dry_run: false` to sync to Overleaf.

---

## What Gets Synced to Overleaf

- Copies all LaTeX source files, `.bib`, and `Figures/` from `build_folder` to Overleaf's `master` branch root.
- **Excludes** repo-only `.latexmkrc`, local aux/log files (`*.aux`, `*.log`, `*.bbl`, etc.), temporary CI files, and personal AI folders.
- When `shared_latex_dir` (e.g. `shared/latex`) exists, bundles it under `shared/latex/` and generates an Overleaf-compatible `latexmkrc` (`$ENV{'TEXINPUTS'} = './shared/latex//:' . ...`) so shared `.cls`, `.sty`, and logos compile out of the box on Overleaf.
- Clones Overleaf's `master`, removes stale deleted files, commits only if changes exist, and pushes fast-forward (`HEAD:refs/heads/master`, never `--force`).

---

## Inputs Reference

| Input | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `project_name` | `string` | *(required)* | Project name defined in the caller workflow. |
| `build_folder` | `string` | *(required)* | LaTeX folder for the selected project (must contain `*main*.tex`). |
| `project_id_secret` | `string` | *(required)* | GitHub Actions secret name storing the Overleaf project ID. |
| `shared_latex_dir` | `string` | `"shared/latex"` | Optional shared LaTeX directory to bundle for Overleaf (set `""` to disable). |
| `allowed_branch` | `string` | `"main"` | Source branch allowed to deploy to Overleaf (strictly `main` or `master` only). |
| `strict_warnings` | `boolean` | `true` | Fail Step 1 validation on any LaTeX/Biber warning or error. |
| `block_ai_folders` | `boolean` | `true` | Block personal AI folders during Step 1 verification. |
| `check_references` | `boolean` | `true` | Verify all `.bib` references have accessible DOIs/URLs during Step 1 verification. |
| `texlive_image` | `string` | `"ghcr.io/xu-cheng/texlive-full:latest"` | TeX Live image for Step 1 verification. |
| `dry_run` | `boolean` | `false` | Stage Overleaf bundle without pushing to Overleaf. |

---

## Troubleshooting

- **Workflow skipped immediately:** Check that you selected **`Branch: main`** in the **Run workflow** dropdown.
- **Missing Overleaf secret error:** Confirm both `OVERLEAF_GIT_TOKEN` and the secret matching `project_id_secret` exist under **Settings → Secrets and variables → Actions** and that the caller job includes `secrets: inherit`.
- **Sync did not run because Validate LaTeX failed:** Fix the LaTeX error/warning or broken reference reported in the **Validate LaTeX** summary, merge to `main`, and re-run.
