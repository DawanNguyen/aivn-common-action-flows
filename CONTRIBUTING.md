# Contributing to `aivn-common-action-flows`

To keep shared GitHub Actions workflows reliable across all AI VIET NAM repositories, please follow these guidelines when adding or updating flows.

## 1. Branch & Commit Conventions

Create a working branch from the latest `main`:

```bash
git switch main
git pull --ff-only
git switch -c feat/add-notebook-check-flow
```

- **Branch prefixes:** `feat/`, `fix/`, `docs/`, or `chore/` (lowercase, hyphen-separated).
- **Commit messages:** Use Conventional Commits in English — `<type>: <short description>` (e.g. `feat: add notebook validation workflow`, `fix: handle empty bib files`).
- Never push directly to `main`; always open a Pull Request.

## 2. Adding or Updating a Reusable Workflow / Action

- **Keep `.github/workflows/` flat:** GitHub Actions does not support subfolders inside `.github/workflows/`. Name reusable workflows `<verb>-<domain>.yml` (e.g. `validate-latex.yml`, `sync-overleaf.yml`).
- **Colocate scripts inside composite actions:** Place helper scripts under `actions/<action-name>/` and invoke them via `${GITHUB_ACTION_PATH}` so consumer repositories never duplicate scripts.
- **Use Node.js 24+ official actions:** Use `actions/checkout@v5`, `actions/upload-artifact@v6`, `actions/download-artifact@v7` (avoid deprecated `@v4` / Node.js 20 actions).
- **Never commit secrets or personal AI folders:** Store tokens and Overleaf project IDs in GitHub Secrets only, and keep `.agents/`, `.claude/`, `.cursor/`, `.gemini/`, etc. out of Git.
- **Keep templates, docs, and tests in sync:** Whenever you add a workflow or change inputs/outputs, update:
  1. Caller template in `templates/caller-<name>.yml`
  2. Reuse guide in `docs/<name>.md` and the catalog table in [README.md](README.md)
  3. Unit and YAML/DAG tests in `tests/`
  4. Release notes in [CHANGELOG.md](CHANGELOG.md)

## 3. Pre-PR Checklist

- [ ] Run the full test suite locally and confirm all tests pass:
  ```bash
  python -m unittest discover -s tests -v
  ```
- [ ] Verify YAML syntax and internal Markdown links.
- [ ] Check `git status` and `git diff --cached` to ensure only intended files are staged (no personal AI folders, build artifacts, or credentials).
- [ ] Open a PR into `main` describing the change, affected inputs/outputs, and verification steps. Wait for at least one team review before merging.

## 4. Releases & Versioning

After merging reviewed changes into `main`, follow [docs/versioning.md](docs/versioning.md) to publish an immutable semver tag (`v1.x.y`) and update the floating major tag (`v1`).
