# aivn-common-action-flows

Central repository of reusable GitHub Actions workflows and composite actions for AI VIET NAM repositories. Consumer repositories reference these flows via `uses: DawanNguyen/aivn-common-action-flows/...` without duplicating scripts or workflow logic.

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

---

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
├── .github/workflows/       # Reusable workflows (workflow_call) + self-test CI
├── actions/                 # Self-contained composite actions & Python helpers
├── templates/               # Copy-paste caller workflows & .gitignore snippet
├── tests/                   # Unit & YAML validation tests
└── docs/                    # Reuse guides & versioning policy
```

## Local Testing & Versioning

```bash
python -m unittest discover -s tests -v
```

See [docs/versioning.md](docs/versioning.md) for tagging (`v1` / `v1.0.0`) and release instructions.

---

## Contributing

To keep shared workflows reliable across all AI VIET NAM repositories, follow these guidelines when adding or updating flows:

### 1. Branch & Commit Conventions
- Create a working branch from the latest default branch (`main`):
  ```bash
  git switch main
  git pull --ff-only
  git switch -c feat/add-notebook-check-flow
  ```
- Use branch prefixes: `feat/`, `fix/`, `docs/`, or `chore/` (lowercase, hyphen-separated).
- Write Conventional Commit messages in English: `<type>: <short description>` (e.g. `feat: add notebook validation workflow`, `fix: handle empty bib files`).

### 2. Adding a New Reusable Workflow or Action
- **Keep `.github/workflows/` flat:** GitHub Actions does not support subfolders inside `.github/workflows/`. Name reusable workflows `<verb>-<domain>.yml` (e.g. `validate-latex.yml`, `sync-overleaf.yml`).
- **Colocate scripts inside composite actions:** Put helper scripts inside `actions/<action-name>/` and invoke them via `${GITHUB_ACTION_PATH}` so consumer repositories never need to duplicate scripts.
- **Stay on Node.js 24+ official actions:** Use `actions/checkout@v5`, `actions/upload-artifact@v6`, `actions/download-artifact@v7` (avoid deprecated `@v4` / Node.js 20 actions).
- **Never commit secrets or personal AI folders:** Keep tokens/project IDs in GitHub Secrets only and keep `.agents/`, `.claude/`, `.cursor/`, `.gemini/`, etc. out of Git.
- **Keep docs & templates in sync:** When adding a workflow or changing inputs, update:
  1. Caller stub in `templates/caller-<name>.yml`
  2. Reuse guide in `docs/<name>.md` and the catalog table in `README.md`
  3. Unit + YAML/DAG tests in `tests/`
  4. Release notes in `CHANGELOG.md`

### 3. Before Opening a Pull Request
- [ ] Run `python -m unittest discover -s tests -v` and ensure all tests pass.
- [ ] Verify YAML syntax and internal Markdown links.
- [ ] Confirm `git status` contains only intended files (no personal AI folders, build artifacts, or credentials).
- [ ] Open a PR into `main` describing the change, affected inputs/outputs, and how it was tested. Wait for at least one team review before merging and moving the floating `v1` tag (see [docs/versioning.md](docs/versioning.md)).
