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
| **Validate LaTeX** | `.github/workflows/validate-latex.yml` | Read-only check on **any branch**: scans modified `.tex` files/folders (or a chosen project on manual run), builds the whole affected folder with strict warning checks, and verifies every `.bib` reference has an accessible DOI/URL. | [docs/validate-latex.md](docs/validate-latex.md) | [templates/caller-validate-latex.yml](templates/caller-validate-latex.yml) |
| **Publish PDF** | `.github/workflows/publish-pdf.yml` | **`main`/`master`-only** deployment: builds validated LaTeX folders and saves compiled PDFs + `build/manifest.json` into a target branch (default: `page` for GitHub Pages) while preserving existing HTML/CSS/JS files. | [docs/publish-pdf.md](docs/publish-pdf.md) | [templates/caller-publish-pdf.yml](templates/caller-publish-pdf.yml) |
| **Publish EPUB** | `.github/workflows/publish-epub.yml` | **`main`/`master`-only** deployment: validates LaTeX folders, converts them to theme-neutral EPUB3 (with MathML & BibTeX), and publishes EPUBs + `build/epub-manifest.json` to `page` while preserving site files and PDFs. | [docs/publish-epub.md](docs/publish-epub.md) | [templates/caller-publish-epub.yml](templates/caller-publish-epub.yml) |
| **Sync Overleaf** | `.github/workflows/sync-overleaf.yml` | **`main`/`master`-only** deployment: runs `validate-latex` first, then bundles and syncs the selected project (plus `shared/latex/`) to Overleaf using secrets. | [docs/sync-overleaf.md](docs/sync-overleaf.md) | [templates/caller-sync-overleaf.yml](templates/caller-sync-overleaf.yml) |
| **Cleanup Merged Branch** | `.github/workflows/cleanup-merged-branch.yml` | Automatically deletes a PR's dev branch after merge into `main`, with guards for fork PRs, unmerged PRs, and protected branches. | [docs/cleanup-merged-branch.md](docs/cleanup-merged-branch.md) | [templates/caller-cleanup-merged-branch.yml](templates/caller-cleanup-merged-branch.yml) |
| **PR Summary** | `.github/workflows/pr-summary.yml` | Automated PR summary & cumulative commit `Change Log` via **Gemini 3.5 Flash-Lite** (`opened`, `synchronize`, `ready_for_review`, `reopened`), updating a single summary comment in place. | [docs/pr-summary.md](docs/pr-summary.md) | [templates/caller-pr-summary.yml](templates/caller-pr-summary.yml) |
| **CanhSatChinhTa** | `.github/workflows/canh-sat-chinh-ta.yml` | On-demand `@CanhSatChinhTa` / `/canh-sat-chinh-ta` check via **Gemini 4 Hydrogen** (`thinking=HIGH`) for English/Vietnamese grammar and AI-slop terms ([docs/ai-slop-rules.md](docs/ai-slop-rules.md)). | [docs/canh-sat-chinh-ta.md](docs/canh-sat-chinh-ta.md) | [templates/caller-canh-sat-chinh-ta.yml](templates/caller-canh-sat-chinh-ta.yml) |

## Composite Actions

| Action | Path | Purpose |
| :--- | :--- | :--- |
| **Detect LaTeX Changes** | [actions/detect-latex-changes](actions/detect-latex-changes/action.yml) | Change detection, `*main*.tex` validation, and personal AI-folder push guard. |
| **Build LaTeX** | [actions/build-latex](actions/build-latex/action.yml) | Standalone/folder LaTeX compilation checks, strict `.log`/`.blg` diagnostics, configurable PDF export (`branch`/`mirror`/`flat`), and cleanup. |
| **Build EPUB** | [actions/build-epub](actions/build-epub/action.yml) | Preprocesses modular AIVN LaTeX folders and converts them to theme-neutral EPUB3 (with MathML & BibTeX `--citeproc`). |
| **Check References** | [actions/check-references](actions/check-references/action.yml) | Audits `.bib` files for `doi`/`url` presence and verifies DOI/URL existence and accessibility. |
| **Publish PDF** | [actions/publish-pdf](actions/publish-pdf/action.yml) | Commits and pushes compiled PDFs (plus optional `build/manifest.json`) to a target branch (e.g. `page`) without modifying existing HTML/CSS/JS files. |
| **Publish EPUB** | [actions/publish-epub](actions/publish-epub/action.yml) | Commits and pushes compiled EPUB3 archives (plus `build/epub-manifest.json` with OPF metadata) to `page` without modifying site files or PDFs. |
| **Sync Overleaf** | [actions/sync-overleaf](actions/sync-overleaf/action.yml) | Bundles clean LaTeX sources + `shared/latex` and pushes fast-forward to Overleaf `master`. |
| **Delete Merged Branch** | [actions/delete-merged-branch](actions/delete-merged-branch/action.yml) | Safely deletes a merged PR's dev branch via GitHub REST API with protected-branch and fork guards. |
| **Route PR Review** | [actions/route-pr-review](actions/route-pr-review/action.yml) | Evaluates PR summary events vs authorized `@CanhSatChinhTa` mention triggers. |
| **Run Gemini Review** | [actions/run-gemini-review](actions/run-gemini-review/action.yml) | Fetches PR diffs via GitHub API, calls Gemini 3.5 Flash-Lite (`pr-summary`) or Gemini 4 Hydrogen (`@CanhSatChinhTa`), and posts PR comments. |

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
│       ├── auto-cleanup-merged-branch.yml # Auto-deletes merged dev branches in this repo
│       ├── auto-pr-summary.yml           # Dogfood PR summary flow in this repo
│       ├── auto-canh-sat-chinh-ta.yml    # Dogfood @CanhSatChinhTa grammar & AI-slop flow in this repo
│       ├── test-samples.yml              # Manual sample validation workflow
│       ├── test-sync-overleaf.yml        # Manual CI -> Overleaf sync test workflow
│       ├── validate-latex.yml            # Reusable LaTeX & reference validation flow
│       ├── publish-pdf.yml               # Reusable LaTeX build & PDF-to-branch publish flow
│       ├── publish-epub.yml              # Reusable LaTeX-to-EPUB3 build & publish flow
│       ├── sync-overleaf.yml             # Reusable main-only Overleaf sync flow
│       ├── cleanup-merged-branch.yml     # Reusable post-merge dev branch cleanup flow
│       ├── pr-summary.yml                # Reusable Flash-Lite PR summary flow
│       └── canh-sat-chinh-ta.yml         # Reusable @CanhSatChinhTa Hydrogen check flow
├── actions/
│   ├── detect-latex-changes/             # Change scanner, *main*.tex check & AI guard
│   ├── build-latex/                      # Standalone/folder LaTeX check & cleanup
│   ├── build-epub/                       # LaTeX preprocessor & Pandoc EPUB3 builder
│   ├── check-references/                 # BibTeX DOI/URL presence & reachability check
│   ├── publish-pdf/                      # Non-destructive PDF + manifest publisher for Pages branches
│   ├── publish-epub/                     # Non-destructive EPUB + epub-manifest publisher for Pages branches
│   ├── sync-overleaf/                    # Overleaf bundler & fast-forward Git sync
│   ├── delete-merged-branch/             # Guarded post-merge branch deletion action
│   ├── route-pr-review/                  # PR summary & @CanhSatChinhTa command router
│   └── run-gemini-review/                # Google AI API PR diff reviewer & commenter
├── samples/
│   ├── README.md                         # Sample fixture usage guide
│   ├── latex-valid/                      # Passing LaTeX + BibTeX sample project
│   ├── latex-invalid-refs/               # Failing Check References fixture
│   └── shared/latex/                     # Sample shared .sty package
├── templates/
│   ├── caller-validate-latex.yml         # Caller stub for validate-latex
│   ├── caller-publish-pdf.yml            # Caller stub for publish-pdf
│   ├── caller-publish-epub.yml           # Caller stub for publish-epub
│   ├── caller-sync-overleaf.yml          # Caller stub for sync-overleaf
│   ├── caller-cleanup-merged-branch.yml  # Caller stub for cleanup-merged-branch
│   ├── caller-pr-summary.yml             # Caller stub for pr-summary
│   ├── caller-canh-sat-chinh-ta.yml      # Caller stub for canh-sat-chinh-ta
│   ├── ai-summary-rules.md               # Optional PR summary schema & anti-slop rules override
│   └── gitignore-ai-folders.txt          # Ignore snippet for personal AI folders
├── tests/
│   ├── test_detect_latex_changes.py
│   ├── test_build_latex.py
│   ├── test_build_epub.py
│   ├── test_check_references.py
│   ├── test_publish_pdf.py
│   ├── test_publish_epub.py
│   ├── test_sync_overleaf.py
│   ├── test_delete_merged_branch.py
│   ├── test_route_pr_review.py
│   ├── test_run_gemini_review.py
│   ├── test_samples.py
│   └── test_workflows.py
└── docs/
    ├── validate-latex.md                 # Step-by-step reuse guide for validate-latex
    ├── publish-pdf.md                    # Step-by-step reuse guide for publish-pdf
    ├── publish-epub.md                   # Step-by-step reuse guide for publish-epub
    ├── sync-overleaf.md                  # Step-by-step reuse guide for sync-overleaf
    ├── cleanup-merged-branch.md          # Step-by-step reuse guide for cleanup-merged-branch
    ├── pr-summary.md                     # Flow rules & reuse guide for pr-summary
    ├── canh-sat-chinh-ta.md              # Flow rules & reuse guide for @CanhSatChinhTa
    ├── ai-slop-rules.md                  # Bilingual (EN/VI) AI-slop & grammar rules for @CanhSatChinhTa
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
