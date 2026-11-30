# Reuse Guide: `validate-latex`

Reusable GitHub Actions workflow (`DawanNguyen/aivn-common-action-flows/.github/workflows/validate-latex.yml@v1`) that verifies a LaTeX project compiles cleanly without warnings and that all BibTeX references have valid, accessible DOIs or URLs. It is **read-only** and runs on **any branch**.

## Workflow Graph

```mermaid
flowchart LR
    S1["Scan Files"] --> S2["Build Standalone"]
    S2 --> S3["Build Whole Folder"]
    S1 -. "when standalone skipped" .-> S3
    S3 -->|"success"| R["Check References"]
```

---

## Step-by-Step Setup in Your Repository

### 1. Check Repository Conventions
- Each LaTeX project folder must directly contain at least one `*main*.tex` root file with `\documentclass{...}` (e.g. `main.tex`, `main-part2.tex`).
- Optional: place a topic `.latexmkrc` in the project folder; if absent, the workflow falls back to `pdflatex` + `biber` with `TEXINPUTS` pointing to `shared/latex//`.
- Optional: place `references.bib` (or any `*.bib` file) directly in the project folder for `Check References`.

### 2. Add `.github/workflows/validate-latex.yml`
Create `.github/workflows/validate-latex.yml` in your repository (based on [templates/caller-validate-latex.yml](../templates/caller-validate-latex.yml)):

```yaml
name: validate-latex

on:
  pull_request:
    types: [opened, synchronize, reopened]
  workflow_dispatch:
    inputs:
      project_name:
        description: "Defined project to validate (manual run only)"
        required: true
        type: choice
        options:
          - continual-learning
      target_tex_files:
        description: "Optional comma-separated .tex files for standalone check"
        required: false
        default: ""
        type: string

permissions:
  contents: read

concurrency:
  group: validate-latex-${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}
  cancel-in-progress: true

jobs:
  validate-latex:
    uses: DawanNguyen/aivn-common-action-flows/.github/workflows/validate-latex.yml@v1
    with:
      build_folder: ${{ github.event_name == 'workflow_dispatch' && (inputs.project_name == 'continual-learning' && 'topics/continual-learning/latex' || '') || '' }}
      target_tex_files: ${{ github.event_name == 'workflow_dispatch' && inputs.target_tex_files || '' }}
      strict_warnings: true
      block_ai_folders: true
      check_references: true
      upload_pdf_artifact: false
```

#### Adding Multiple Projects
Add each new project name under `inputs.project_name.options` and chain the mapping in `build_folder`:

```yaml
        options:
          - continual-learning
          - knowledge-distillation
```

```yaml
      build_folder: >-
        ${{ github.event_name != 'workflow_dispatch' && '' ||
            inputs.project_name == 'continual-learning' && 'topics/continual-learning/latex' ||
            inputs.project_name == 'knowledge-distillation' && 'topics/knowledge-distillation/latex' || '' }}
```

### 3. Ignore Personal AI Folders Locally
Append [templates/gitignore-ai-folders.txt](../templates/gitignore-ai-folders.txt) to your repository's `.gitignore` so personal `.agents/`, `.claude/`, `.cursor/`, `.gemini/`, etc. are never accidentally pushed.

---

## How to Run

### Automatic Run (on Pull Requests)
1. Open a Pull Request (or push new commits to an open PR — `opened`, `synchronize`, `reopened`). Older in-progress runs for the same PR are cancelled automatically.
2. **Scan Files** inspects the PR diff (`base...head`):
   - Fails immediately if personal AI folders are added or modified (when `block_ai_folders: true`).
   - Proceeds only if a `.tex` file changed OR a file inside an immediate `.tex` folder (depth 1, ignoring subfolders) changed. Otherwise stops cleanly.
3. **Build Standalone** compiles any directly updated `.tex` file one by one (auto-wrapping chapter fragments with their parent `main*.tex` preamble). Skipped if no `.tex` file was directly modified.
4. **Build Whole Folder** compiles all `*main*.tex` documents in every affected folder (runs whether **Build Standalone** succeeded or was skipped).
5. **Check References** runs only after **Build Whole Folder** succeeds, auditing every `.bib` entry in the affected folder(s).

### Manual Run (on any branch)
1. Make sure `.github/workflows/validate-latex.yml` exists on your default branch (`main`) so GitHub displays the **Run workflow** button.
2. Open **Actions → validate-latex → Run workflow**.
3. Pick any branch, choose `project_name`, optionally enter `target_tex_files`, and click **Run workflow**.

---

## Inputs Reference

| Input | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `build_folder` | `string` | `""` | Project folder to validate directly (manual run); leave empty on `push` to scan modified folders. |
| `target_tex_files` | `string` | `""` | Optional comma-separated `.tex` file paths for standalone check. |
| `strict_warnings` | `boolean` | `true` | Fail on any remaining LaTeX/Biber warning or error in final `.log`/`.blg`. |
| `block_ai_folders` | `boolean` | `true` | Block pushes that add or modify personal AI folders. |
| `check_references` | `boolean` | `true` | Verify all `.bib` references have an accessible `doi` or `url` after build passes. |
| `upload_pdf_artifact` | `boolean` | `false` | Optionally upload compiled PDFs (`<export_root>/<branch>/<folder>@<stem>.pdf`) as a 7-day artifact on success. |
| `export_root` | `string` | `"build"` | Root folder prefix in exported PDF paths (when `upload_pdf_artifact: true`). |
| `texlive_image` | `string` | `"ghcr.io/xu-cheng/texlive-full:latest"` | TeX Live container image for validation. |

---

## Understanding Failures

- **Personal AI folder detected:** Run `git rm -r --cached <folder>` to untrack the folder while keeping your local copy.
- **LaTeX / Biber warning or error (`strict_warnings: true`):** Inspect the **Job Summary** table or download the uploaded `latex-standalone-failure-logs` / `latex-folder-failure-logs` artifact (contains `.log` and `.blg`).
- **`Check References` failure:** Open the **Check References Summary** in the run's **Summary** tab:
  - **Step (1):** Lists every citation key missing both `doi` and `url`.
  - **Step (2):** Lists every `doi` (checked via DOI Handle API) or `url` (checked via HTTP `HEAD`/`GET`) that returned 404/error or could not be reached.
