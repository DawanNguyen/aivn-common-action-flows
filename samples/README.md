# Samples

Minimal LaTeX sample projects used to test all workflows and composite actions in `aivn-common-action-flows` locally and on GitHub Actions.

| Sample | Purpose | Expected Result |
| :--- | :--- | :--- |
| `samples/latex-valid/` | Clean multi-file LaTeX project (`main.tex` + `section-intro.tex` + `references.bib` + `.latexmkrc`) using `samples/shared/latex/sample_style.sty`. | **PASS** across `Scan Files`, `Build Standalone`, `Build Whole Folder`, `Check References`, and `Sync Overleaf (dry-run)`. |
| `samples/latex-invalid-refs/` | Compilable LaTeX project whose `references.bib` intentionally includes an entry missing `doi`/`url` and an inaccessible DOI/URL. | Builds cleanly, then **FAIL** at `Check References`. |
| `samples/shared/latex/` | Minimal shared `.sty` file used to verify `TEXINPUTS` resolution and Overleaf `shared/latex/` bundling. | Loaded via `.latexmkrc` locally and bundled into `shared/latex/` for Overleaf. |

## Running Sample Tests

### Local Unit Tests (No TeX Live Required)
```bash
python -m unittest discover -s tests -v
```

### Live GitHub Actions Smoke Test
Trigger **Actions → Test Samples → Run workflow** on any branch to run all local composite actions (`./actions/detect-latex-changes`, `./actions/build-latex`, `./actions/check-references`, and `./actions/sync-overleaf` in dry-run mode) against `samples/latex-valid` or `samples/latex-invalid-refs`.
