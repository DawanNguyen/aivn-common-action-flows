<div align="center">

# ⚙️ AI VIET NAM · COMMON ACTION FLOWS

### Reusable CI/CD · Automated Validation · Seamless Deployment

**Central repository of reusable GitHub Actions workflows and composite actions — [AI VIET NAM](https://aivietnam.edu.vn)**

![Platform](https://img.shields.io/badge/Platform-GitHub_Actions-2088FF?style=for-the-badge&logo=githubactions&logoColor=white)
![LaTeX](https://img.shields.io/badge/LaTeX-Validation-008080?style=for-the-badge&logo=latex&logoColor=white)
![Overleaf](https://img.shields.io/badge/Overleaf-Git_Sync-47A141?style=for-the-badge&logo=overleaf&logoColor=white)

[**🌐 AI VIET NAM Website**](https://aivietnam.edu.vn) &nbsp;·&nbsp; [**✅ Validate LaTeX**](docs/validate-latex.md) &nbsp;·&nbsp; [**🍃 Sync Overleaf**](docs/sync-overleaf.md) &nbsp;·&nbsp; [**🤝 Contributing**](CONTRIBUTING.md)

---

*Write once, validate everywhere, deploy safely.*

</div>

Consumer repositories reference these flows via `uses: DawanNguyen/aivn-common-action-flows/...` without duplicating scripts or workflow boilerplate.

## Available Flows & Reuse Guides

| Flow | Reusable Workflow | Purpose | Step-by-Step Guide | Caller Template |
| :--- | :--- | :--- | :--- | :--- |
| **Validate LaTeX** | `.github/workflows/validate-latex.yml` | Read-only check on **any branch**: scans modified files (or a chosen project on manual run), builds standalone + whole folder with strict warning checks, and verifies every `.bib` reference has an accessible DOI/URL. | [docs/validate-latex.md](docs/validate-latex.md) | [templates/caller-validate-latex.yml](templates/caller-validate-latex.yml) |
| **Sync Overleaf** | `.github/workflows/sync-overleaf.yml` | **`main`-branch only** deployment: runs `validate-latex` first, then bundles and syncs the selected project (plus `shared/latex/`) to Overleaf using secrets. | [docs/sync-overleaf.md](docs/sync-overleaf.md) | [templates/caller-sync-overleaf.yml](templates/caller-sync-overleaf.yml) |

## Quick Reuse Summary

### 1. Reuse `validate-latex` (Any Branch)
1. Copy [templates/caller-validate-latex.yml](templates/caller-validate-latex.yml) → `.github/workflows/validate-latex.yml` in your repo.
2. Update `inputs.project_name.options` and the `build_folder` mapping with your repo's LaTeX project(s).
3. Append [templates/gitignore-ai-folders.txt](templates/gitignore-ai-folders.txt) to your repo's `.gitignore`.
4. Push to any branch (auto-scans modified `.tex` folders) or run manually from **Actions → validate-latex → Run workflow**.

Full instructions & multi-project examples: **[docs/validate-latex.md](docs/validate-latex.md)**.

### 2. Reuse `sync-overleaf` (`main` Branch Only)
1. Add GitHub Actions Secrets in your repo (**Settings → Secrets and variables → Actions**):
   - `OVERLEAF_GIT_TOKEN` (from Overleaf **Account Settings → Git Integration**)
   - `OVERLEAF_PROJECT_ID_<PROJECT>` (24-character Overleaf project ID from the project URL)
2. Copy [templates/caller-sync-overleaf.yml](templates/caller-sync-overleaf.yml) → `.github/workflows/sync-overleaf.yml` in your repo and map each `project_name` to its `build_folder` and `project_id_secret`.
3. Run from **Actions → sync-overleaf → Run workflow** on **`Branch: main`**.

Full instructions, bundling details & troubleshooting: **[docs/sync-overleaf.md](docs/sync-overleaf.md)**.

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
├── README.md                # Project overview & quick reuse summary
├── CONTRIBUTING.md          # Team contribution rules & PR checklist
├── CHANGELOG.md             # Release history
├── .github/workflows/       # Reusable workflows (workflow_call) + self-test CI
├── actions/                 # Self-contained composite actions & Python helpers
├── templates/               # Copy-paste caller workflows & .gitignore snippet
├── tests/                   # Unit & YAML validation tests
└── docs/                    # Reuse guides & versioning policy
```

## Contributing & Versioning

- See [CONTRIBUTING.md](CONTRIBUTING.md) for branching, commit conventions, workflow rules, and PR checklist.
- See [docs/versioning.md](docs/versioning.md) for tagging (`v1` / `v1.0.0`) and release instructions.

---

<div align="center">

**[AI VIET NAM](https://aivietnam.edu.vn) · 2026**<br>
*Reusable workflows for reliable learning materials and research repositories.*

</div>
