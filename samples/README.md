# Samples

Minimal LaTeX sample projects used to test all workflows and composite actions in `aivn-common-action-flows` locally and on GitHub Actions.

| Sample | Purpose | Expected Result |
| :--- | :--- | :--- |
| `samples/latex-valid/` | Clean multi-file LaTeX project (`main.tex` + `section-intro.tex` + `references.bib` + `.latexmkrc`) using `samples/shared/latex/sample_style.sty`. | **PASS** across `CI` (`Scan Files`, `Build Standalone`, `Build Whole Folder`, `Check References`) and `Test Sync Overleaf`. |
| `samples/latex-invalid-refs/` | Compilable LaTeX project whose `references.bib` intentionally includes an entry missing `doi`/`url` and an inaccessible DOI/URL. | Builds cleanly, then **FAIL** at `Check References`. |
| `samples/shared/latex/` | Minimal shared `.sty` file used to verify `TEXINPUTS` resolution and Overleaf `shared/latex/` bundling. | Loaded via `.latexmkrc` locally and bundled into `shared/latex/` for Overleaf. |

## Running Sample Tests

### 1. Local Unit Tests (No TeX Live Required)
```bash
python -m unittest discover -s tests -v
```

### 2. Validate Samples (`Test Samples` Workflow, Any Branch)
Open **Actions → Test Samples → Run workflow**, choose `latex-valid` or `latex-invalid-refs`, and click **Run workflow**.

### 3. Sync Sample to Overleaf (`Test Sync Overleaf` Workflow)
1. Create a blank test project on Overleaf and copy its 24-character Project ID from `https://www.overleaf.com/project/<OVERLEAF_PROJECT_ID>`.
2. Add two secrets in **Settings → Secrets and variables → Actions**:
   - `OVERLEAF_GIT_TOKEN` (from Overleaf **Account Settings → Git Integration**)
   - `OVERLEAF_PROJECT_ID_SAMPLE` (the 24-character test project ID)
3. Open **Actions → Test Sync Overleaf → Run workflow**:
   - **Node 1 (`run-ci`):** Runs all CI checks (unit tests, scan, standalone build, folder build, reference check) inside a single node.
   - **Node 2 (`sync-to-project`):** Runs only after `run-ci` passes.
   - Use `dry_run: true` to test staging on any branch, or select **`Branch: main`** with `dry_run: false` for a live push to Overleaf.
4. Open the test Overleaf project and click **Recompile** to verify `main.tex`, `section-intro.tex`, `references.bib`, `shared/latex/sample_style.sty`, and generated `latexmkrc` compile cleanly.
