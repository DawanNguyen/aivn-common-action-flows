# Samples

Minimal LaTeX sample projects used to test all workflows and composite actions in `aivn-common-action-flows` locally and on GitHub Actions.

| Sample | Purpose | Expected Result |
| :--- | :--- | :--- |
| `samples/latex-valid/` | Clean multi-file LaTeX project (`main.tex` + `section-intro.tex` + `references.bib` + `.latexmkrc`) using `samples/shared/latex/sample_style.sty`. | **PASS** across `Scan Files`, `Build Standalone`, `Build Whole Folder`, `Check References`, and `Sync Overleaf`. |
| `samples/latex-invalid-refs/` | Compilable LaTeX project whose `references.bib` intentionally includes an entry missing `doi`/`url` and an inaccessible DOI/URL. | Builds cleanly, then **FAIL** at `Check References` (and skips `Sync Overleaf`). |
| `samples/shared/latex/` | Minimal shared `.sty` file used to verify `TEXINPUTS` resolution and Overleaf `shared/latex/` bundling. | Loaded via `.latexmkrc` locally and bundled into `shared/latex/` for Overleaf. |

## Running Sample Tests

### 1. Local Unit Tests (No TeX Live Required)
```bash
python -m unittest discover -s tests -v
```

### 2. GitHub Actions Dry-Run Smoke Test (Any Branch)
Open **Actions → Test Samples → Run workflow**, choose `latex-valid` or `latex-invalid-refs`, keep `overleaf_dry_run: true`, and click **Run workflow**.

### 3. Live Overleaf Sync Test (`main` Branch Only)
1. Create a blank test project on Overleaf and copy its 24-character Project ID from `https://www.overleaf.com/project/<OVERLEAF_PROJECT_ID>`.
2. Add two secrets in **Settings → Secrets and variables → Actions**:
   - `OVERLEAF_GIT_TOKEN` (from Overleaf **Account Settings → Git Integration**)
   - `OVERLEAF_PROJECT_ID_SAMPLE` (the 24-character test project ID)
3. Open **Actions → Test Samples → Run workflow**, select **`Branch: main`**, set `sample_project: latex-valid`, set `overleaf_dry_run: false`, and click **Run workflow**.
4. Open the test Overleaf project and click **Recompile** to verify `main.tex`, `section-intro.tex`, `references.bib`, `shared/latex/sample_style.sty`, and generated `latexmkrc` compile cleanly.
