## Summary
<!-- Briefly describe what changed and why. -->

## Type of Change
- [ ] `feat` — New reusable workflow, composite action, or capability
- [ ] `fix` — Bug fix
- [ ] `docs` — Documentation or template update
- [ ] `chore` / `refactor` / `test` — Maintenance or tests
- [ ] **Breaking change** (requires major tag bump, e.g. `v2`)

## Workflow / Action Contract Changes
<!-- List any added, modified, or removed inputs, outputs, permissions, or required GitHub Secrets. Write "None" if unchanged. -->
- **Inputs / Outputs:** None
- **Permissions / Secrets:** None

## Verification
<!-- Paste commands run and results (and link/screenshot of a live Actions run if applicable). -->
- [ ] `python -m unittest discover -s tests -v`

## Pre-Merge Checklist
- [ ] Followed branch, commit, and file naming conventions in `CONTRIBUTING.md`.
- [ ] Used Node.js 24+ official actions (`checkout@v5`, `upload-artifact@v6`, `download-artifact@v7`).
- [ ] Updated `templates/`, `docs/`, `README.md`, and `CHANGELOG.md` where applicable.
- [ ] Added or updated unit and YAML/DAG tests in `tests/`.
- [ ] Confirmed no secrets, build artifacts, or personal AI folders (`.agents/`, `.claude/`, etc.) are included.
