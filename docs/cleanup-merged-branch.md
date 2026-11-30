# Reuse Guide: `cleanup-merged-branch`

Reusable GitHub Actions workflow (`DawanNguyen/aivn-common-action-flows/.github/workflows/cleanup-merged-branch.yml@v1`) that automatically deletes a pull request's dev branch right after the PR is merged into `main`.

## Workflow Graph

```mermaid
flowchart LR
    M["PR Merged into main"] -->|"same-repo & non-protected"| D["cleanup-merged-branch"]
```

### Built-in Safety Guards
1. **Merged PRs only:** Closed-but-unmerged PRs are always skipped.
2. **Target base branch only:** Only runs when merged into `target_base_branch` (default: `main`).
3. **Same-repository only:** Fork PRs are skipped cleanly.
4. **Protected branch guard:** Never deletes `target_base_branch` or any branch matching `protected_branches` (default: `main,master,develop,release/*`).
5. **Optional prefix allow-list:** Set `allowed_prefixes` (e.g. `feat/,fix/,docs/,chore/,refactor/,test/`) if you only want typed dev branches deleted.
6. **Idempotent:** If the branch was already deleted (manually or by GitHub's auto-delete setting), the step succeeds cleanly instead of failing.

---

## Step-by-Step Setup in Your Repository

1. Create `.github/workflows/cleanup-merged-branch.yml` in your repository (based on [templates/caller-cleanup-merged-branch.yml](../templates/caller-cleanup-merged-branch.yml)):

```yaml
name: cleanup-merged-branch

on:
  pull_request:
    types: [closed]
    branches: [main]

permissions:
  contents: write

jobs:
  cleanup-merged-branch:
    if: >-
      github.event.pull_request.merged == true &&
      github.event.pull_request.head.repo.full_name == github.repository
    uses: DawanNguyen/aivn-common-action-flows/.github/workflows/cleanup-merged-branch.yml@v1
    with:
      target_base_branch: main
      protected_branches: main,master,develop,release/*
      allowed_prefixes: ""
      dry_run: false
```

2. Ensure GitHub Actions has write permission for `GITHUB_TOKEN` (no extra secrets required — `permissions: contents: write` uses the built-in `github.token`).
3. Merge the workflow into `main`. Every subsequent same-repo PR merged into `main` will automatically delete its dev branch and post a summary in the Actions run.

---

## Inputs Reference

| Input | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `target_base_branch` | `string` | `"main"` | Only delete head branches merged into this base branch. |
| `protected_branches` | `string` | `"main,master,develop,release/*"` | Comma-separated branch names or glob patterns that are never deleted. |
| `allowed_prefixes` | `string` | `""` | Optional comma-separated prefixes (e.g. `feat/,fix/,docs/,chore/`). Empty allows any non-protected branch. |
| `dry_run` | `boolean` | `false` | Evaluate all guards and log the decision without deleting the branch. |
