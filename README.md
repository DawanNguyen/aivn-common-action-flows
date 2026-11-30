<div align="center">

# ⚙️ AI VIET NAM · COMMON ACTION FLOWS

### Reusable CI/CD · Automated Validation · Seamless Deployment

**Central repository of reusable GitHub Actions workflows and composite actions — [AI VIET NAM](https://aivietnam.edu.vn)**

---

*Write once, validate everywhere, deploy safely.*

</div>

Consumer repositories reference these flows via `uses: DawanNguyen/aivn-common-action-flows/...` without duplicating scripts or workflow boilerplate.

## Available Flows & Reuse Guides

| Flow | Reusable Workflow | Purpose | Step-by-Step Guide | Caller Template |
| :--- | :--- | :--- | :--- | :--- |
| **Validate LaTeX** | `.github/workflows/validate-latex.yml` | Read-only check on **any branch**: scans modified files (or a chosen project on manual run), builds standalone + whole folder with strict warning checks, and verifies every `.bib` reference has an accessible DOI/URL. | [docs/validate-latex.md](docs/validate-latex.md) | [templates/caller-validate-latex.yml](templates/caller-validate-latex.yml) |
| **Sync Overleaf** | `.github/workflows/sync-overleaf.yml` | **`main`-branch only** deployment: runs `validate-latex` first, then bundles and syncs the selected project (plus `shared/latex/`) to Overleaf using secrets. | [docs/sync-overleaf.md](docs/sync-overleaf.md) | [templates/caller-sync-overleaf.yml](templates/caller-sync-overleaf.yml) |

## Composite Actions

| Action | Path | Purpose |
| :--- | :--- | :--- |
| **Detect LaTeX Changes** | [actions/detect-latex-changes](actions/detect-latex-changes/action.yml) | Change detection, `*main*.tex` validation, and personal AI-folder push guard. |
| **Build LaTeX** | [actions/build-latex](actions/build-latex/action.yml) | Standalone/folder LaTeX compilation checks, strict `.log`/`.blg` diagnostics, optional PDF export, and cleanup. |
| **Check References** | [actions/check-references](actions/check-references/action.yml) | Audits `.bib` files for `doi`/`url` presence and verifies DOI/URL existence and accessibility. |
| **Sync Overleaf** | [actions/sync-overleaf](actions/sync-overleaf/action.yml) | Bundles clean LaTeX sources + `shared/latex` and pushes fast-forward to Overleaf `master`. |

## Repository Layout

```text
.
├── README.md                             # Project overview & catalog
├── CONTRIBUTING.md                       # Team contribution rules & PR checklist
├── CHANGELOG.md                          # Release history
├── LICENSE
├── .github/
│   ├── CODEOWNERS                        # Default PR code owner (@DawanNguyen)
│   ├── pull_request_template.md          # Standard PR description & checklist
│   └── workflows/
│       ├── ci.yml                        # Self-test workflow (unit tests + sample validation)
│       ├── test-samples.yml              # Manual sample validation workflow
│       ├── test-sync-overleaf.yml        # Manual CI -> Overleaf sync test workflow
│       ├── validate-latex.yml            # Reusable LaTeX & reference validation flow
│       └── sync-overleaf.yml             # Reusable main-only Overleaf sync flow
├── actions/
│   ├── detect-latex-changes/             # Change scanner, *main*.tex check & AI guard
│   ├── build-latex/                      # Standalone/folder LaTeX check & cleanup
│   ├── check-references/                 # BibTeX DOI/URL presence & reachability check
│   └── sync-overleaf/                    # Overleaf bundler & fast-forward Git sync
├── samples/
│   ├── README.md                         # Sample fixture usage guide
│   ├── latex-valid/                      # Passing LaTeX + BibTeX sample project
│   ├── latex-invalid-refs/               # Failing Check References fixture
│   └── shared/latex/                     # Sample shared .sty package
├── templates/
│   ├── caller-validate-latex.yml         # Caller stub for validate-latex
│   ├── caller-sync-overleaf.yml          # Caller stub for sync-overleaf
│   └── gitignore-ai-folders.txt          # Ignore snippet for personal AI folders
├── tests/
│   ├── test_detect_latex_changes.py
│   ├── test_build_latex.py
│   ├── test_check_references.py
│   ├── test_sync_overleaf.py
│   ├── test_samples.py
│   └── test_workflows.py
└── docs/
    ├── validate-latex.md                 # Step-by-step reuse guide for validate-latex
    ├── sync-overleaf.md                  # Step-by-step reuse guide for sync-overleaf
    └── versioning.md                     # Tagging (v1 / v1.x.y) & release policy
```

## Contributing & Versioning

- See [CONTRIBUTING.md](CONTRIBUTING.md) for branching, commit conventions, workflow rules, and PR checklist.
- See [docs/versioning.md](docs/versioning.md) for tagging (`v1` / `v1.0.0`) and release instructions.

## Main Contributor

<div align="center">

**Nguyen Hoang Nguyen**

---

**[AI VIET NAM](https://aivietnam.edu.vn) · 2026**<br>
*Reusable workflows for reliable learning materials and research repositories.*

</div>
