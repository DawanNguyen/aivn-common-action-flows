# Contributing to `aivn-common-action-flows`

To keep shared GitHub Actions workflows consistent and reliable across all AI VIET NAM repositories, please follow these rules whenever contributing to this repository.

---

## 1. Naming Conventions

### Branches
Format: `<type>/<short-description>` — lowercase, ASCII only, words separated by hyphens (`-`). Never push directly to `main`.

| Prefix | Purpose | Example |
| :--- | :--- | :--- |
| `feat` | Add a new reusable workflow, composite action, or feature | `feat/add-notebook-validation` |
| `fix` | Fix a bug in a workflow, action, or helper script | `fix/handle-empty-bib-file` |
| `docs` | Update guides, README, or templates | `docs/clarify-overleaf-secrets` |
| `chore` | Tooling, CI maintenance, or dependency bumps | `chore/upgrade-actions-node24` |
| `refactor` | Internal restructuring with no behavior change | `refactor/simplify-bibtex-parser` |
| `test` | Add or improve unit / YAML tests | `test/add-reference-edge-cases` |

Start every branch from the latest `main`:

```bash
git switch main
git pull --ff-only
git switch -c feat/add-notebook-validation
```

### Commit Messages
Follow **Conventional Commits** in English: `<type>: <short imperative description>` or `<type>(<scope>): <short description>`.

```text
feat(latex): add BibTeX DOI and URL accessibility check
fix(overleaf): redact project ID from git stderr output
docs: add multi-project mapping example to validate-latex guide
```

### No AI Attribution
Commits and pull request descriptions carry no AI attribution, such as a `Co-Authored-By` trailer naming Claude or a "Generated with Claude Code" line. This also applies to tag messages, merge messages, and release notes.

### Files, Folders, Inputs & Secrets

| Category | Location | Convention | Example |
| :--- | :--- | :--- | :--- |
| **Reusable workflows** | `.github/workflows/` *(must stay flat, no subfolders)* | `<verb>-<domain>.yml` (kebab-case) | `validate-latex.yml`, `sync-overleaf.yml` |
| **Composite actions** | `actions/<name>/` | Folder: `<verb>-<domain>` (kebab-case) + `action.yml` | `actions/check-references/action.yml` |
| **Action scripts** | `actions/<name>/` | `snake_case.py` colocated with `action.yml` | `actions/check-references/check_references.py` |
| **Caller templates** | `templates/` | `caller-<workflow-name>.yml` | `templates/caller-validate-latex.yml` |
| **Documentation** | `docs/` | `<workflow-or-topic>.md` (kebab-case) | `docs/validate-latex.md`, `docs/versioning.md` |
| **Unit & YAML tests** | `tests/` | `test_<module_or_area>.py` (snake_case) | `tests/test_check_references.py` |
| **Workflow inputs (`workflow_call`)** | `.github/workflows/*.yml` | `snake_case` | `build_folder`, `strict_warnings`, `check_references` |
| **Composite action inputs** | `actions/*/action.yml` | `kebab-case` | `target-folders-json`, `strict-warnings` |
| **GitHub Secrets** | Repo Settings → Secrets | `UPPER_SNAKE_CASE` with service prefix | `OVERLEAF_GIT_TOKEN`, `OVERLEAF_PROJECT_ID_<PROJECT>` |
| **Release tags** | Git tags on `main` | Semver `v<major>.<minor>.<patch>` + floating `v<major>` | `v1.0.0`, `v1` |

### Technical & Hygiene Rules
- **Colocate scripts inside `actions/<name>/`** and invoke them via `${GITHUB_ACTION_PATH}` so consumer repos never duplicate scripts.
- **Use Node.js 24+ official actions** (`actions/checkout@v5`, `actions/upload-artifact@v6`, `actions/download-artifact@v7`). Deprecated `@v4` (Node.js 20) actions are rejected by `tests/test_workflows.py`.
- **Never commit secrets or personal AI folders:** Keep tokens/project IDs in GitHub Secrets only, and never stage `.agents/`, `.claude/`, `.cursor/`, `.codex/`, `.gemini/`, `.windsurf/`, or `.aider*`.

---

## 2. What Every Pull Request Must Include

### Required Deliverables
Depending on the scope of your change, a PR adding or modifying a workflow/action must include:

1. **Implementation:** Reusable workflow in `.github/workflows/` and/or composite action in `actions/<name>/` (with minimal `permissions:` — default `contents: read`).
2. **Caller Template:** Matching stub in `templates/caller-<name>.yml` updated for any new or changed inputs.
3. **Documentation:** Updated reuse guide in `docs/<name>.md` and catalog table in [README.md](README.md).
4. **Automated Tests:** Unit tests in `tests/test_<name>.py` and YAML/DAG checks in `tests/test_workflows.py`.
5. **Changelog Entry:** Summary of user-facing changes in [CHANGELOG.md](CHANGELOG.md).

### Required PR Description
GitHub automatically loads [.github/pull_request_template.md](.github/pull_request_template.md). Every PR description must fill in:

1. **Summary & Motivation:** What changed and why.
2. **Type of Change:** Feature, bug fix, docs, chore, or breaking change (note if `@v2` is needed).
3. **Contract Changes:** Added/changed inputs, outputs, required permissions, or required secrets (write `None` if unchanged).
4. **Verification:** Exact local test command and result (`python -m unittest discover -s tests -v`), plus link or screenshot of any live workflow run / graph check.
5. **Pre-Merge Checklist:**
   - [ ] All unit and YAML tests pass locally and in GitHub Actions `CI`.
   - [ ] All internal Markdown links are valid.
   - [ ] `templates/`, `docs/`, `README.md`, and `CHANGELOG.md` are updated where applicable.
   - [ ] No secrets, tokens, build outputs, or personal AI folders are staged.
   - [ ] Backwards compatibility with existing `@v1` callers is preserved (or a major bump is documented).

---

## 3. Review, Merge & Release

- Open the PR targeting `main` and request review from at least one team member.
- Ensure the `CI` workflow passes before merging.
- After merging into `main`, follow [docs/versioning.md](docs/versioning.md) to publish the next semver tag (`v1.x.y`) and update the floating major tag (`v1`).
