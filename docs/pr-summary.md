# Reuse Guide: `pr-summary`

Reusable GitHub Actions workflow (`DawanNguyen/aivn-common-action-flows/.github/workflows/pr-summary.yml@v1`) for automated Pull Request summaries powered by Gemini 3.5 Flash-Lite (`gemini-3.5-flash-lite`).

For on-demand bilingual grammar and AI-slop checking with `@CanhSatChinhTa` on Gemini 4 Hydrogen, see [docs/canh-sat-chinh-ta.md](canh-sat-chinh-ta.md).

## Workflow Graph

```mermaid
flowchart TD
    E1["PR Created or Commit Pushed<br/>(opened / synchronize / ready_for_review / reopened)"] --> R["route-review"]
    E2["Manual Dispatch<br/>(workflow_dispatch)"] --> R

    R -->|"Skipped (draft, fork, bot,<br/>skip label, or non-PR push)"| S["Skip cleanly (no API call)"]
    R -->|"Auto or Manual Summary"| FL["ai-review<br/>Gemini 3.5 Flash-Lite"]

    FL --> P1["Post or Update Whole-PR Summary<br/>+ Cumulative Change Log"]
```

---

## Rules & Model Policy

### 1. Trigger Rules & Model Selection

| Event | Required Conditions | Model Used | Behavior |
| :--- | :--- | :--- | :--- |
| `pull_request` (`opened`, `synchronize`, `ready_for_review`, `reopened`) | Open PR, non-draft, same-repo, non-bot author, no `skip-ai-review` label | **Gemini 3.5 Flash-Lite** (`gemini-3.5-flash-lite`) | Generates `Summary` and `Changes` from the whole PR diff, and appends new push commits (`before..after`) to `Change Log` in the same comment |
| `workflow_dispatch` | Valid `pr_number` for an open non-fork PR | **Gemini 3.5 Flash-Lite** (`gemini-3.5-flash-lite`) | Refreshes the PR summary comment in place |

### 2. Strict Precedence Rules

1. **Never run before a pull request exists:** Raw `push` events without an open PR are always blocked. Summaries require a valid open PR number.
2. **Whole-PR summary + incremental Change Log on pushes:** Top sections (`Summary`, `Changes`, `Review Focus`, `File Diff Manifest`, `Verification & Gaps`) always reflect the whole PR diff (`/pulls/{pr}/files`). When `pull_request` fires `synchronize`, the runner also fetches `/compare/{before}..{after}` so `Change Log` appends the new commit-by-commit changes (falling back to PR commits if `before` was rewritten by a force-push).
3. **Single idempotent comment:** Updates the existing `<!-- aivn-ai-review:auto-summary -->` comment in place rather than creating duplicate comments, while keeping each commit row (`Commit` with direct commit link, `Commit Date` in `YYYY/MM/DD HH:mm` sorted latest first, `Title`, `Summary`) in the `Change Log` table.
4. **Summary-only scope:** Comment mentions (`@CanhSatChinhTa`) belong to the separate [canh-sat-chinh-ta](canh-sat-chinh-ta.md) workflow.

### 3. Summary & Anti-Slop Rules

- **Summary rules:** Built-in rules live in [actions/run-gemini-review/ai-summary-rules.md](../actions/run-gemini-review/ai-summary-rules.md) (override per repo via [templates/ai-summary-rules.md](../templates/ai-summary-rules.md) copied to `.github/ai-summary-rules.md`).
- Enforces `responseJsonSchema` (`PR_SUMMARY_SCHEMA`) and renders a single comment containing:
  - **Header:** `Pull Request Summary`, `pr_type`, `risk_level`, and file/line `Scope`.
  - **Sections:** Summary, Changes, Review Focus, collapsible File Diff Manifest, Verification & Gaps, and a cumulative per-commit Change Log table.

### 4. Security & File Filtering

1. **Fork PR guard:** `allow_fork_prs: false` skips fork PRs in both the router and the runner before any Gemini API call.
2. **File filters:** Use `include_globs` (default `*`) and `exclude_globs` to filter PR diff files, `max_files` (`60`) and `max_diff_chars` (`120000`) to bound prompt size, and optional `context_files` for read-only repo files outside the PR diff.
3. **Secret hygiene:** `GEMINI_API_KEY` is sent only in the `x-goog-api-key` header and redacted from any error output.

---

## Step-by-Step Setup in Your Repository

1. Add repository secret **`GEMINI_API_KEY`** in **Settings → Secrets and variables → Actions**.
2. Copy [templates/caller-pr-summary.yml](../templates/caller-pr-summary.yml) into `.github/workflows/pr-summary.yml`.
3. *(Optional)* Copy [templates/ai-summary-rules.md](../templates/ai-summary-rules.md) to `.github/ai-summary-rules.md`, or add `.github/ai-review-rules.md` for repo-specific technical checks.

---

## Inputs & Secrets Reference

| Name | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `summary_model` | `string` | `"gemini-3.5-flash-lite"` | Google AI API model ID for PR summaries. |
| `skip_drafts` | `boolean` | `true` | Skip auto-summary while PR is draft. |
| `skip_label` | `string` | `"skip-ai-review"` | Label that opts a PR out of auto-summary. |
| `allow_fork_prs` | `boolean` | `false` | Allow fork PRs (keep `false` to protect `GEMINI_API_KEY`). |
| `include_globs` | `string` | `"*"` | Comma-separated globs selecting which PR files are summarized. |
| `exclude_globs` | `string` | *(lockfiles, binaries, minified)* | Comma-separated globs excluded from diff summary. |
| `context_files` | `string` | `""` | Optional relative repo files outside the PR diff included as read-only context. |
| `summary_rules_file` | `string` | `".github/ai-summary-rules.md"` | Optional repo override for built-in `ai-summary-rules.md`. |
| `repo_rules_file` | `string` | `".github/ai-review-rules.md"` | Optional repo file with technical review guidelines. |
| `max_diff_chars` | `number` | `120000` | Maximum diff characters sent to Google AI API. |
| `max_files` | `number` | `60` | Maximum number of changed files sent to Google AI API. |
| `custom_instructions` | `string` | `""` | Extra prompt instructions from caller workflow. |
| `review_language` | `string` | `"English"` | Output language for PR summaries. |
| `timezone` | `string` | `"Asia/Ho_Chi_Minh"` | IANA timezone name or UTC offset used to format `Commit Date` (`YYYY/MM/DD HH:mm`) in `Change Log`. |
| `manual_pr_number` | `string` | `""` | PR number when invoked manually via `workflow_dispatch`. |
| `manual_prompt` | `string` | `""` | Optional focus prompt when invoked manually via `workflow_dispatch`. |
| `dry_run` | `boolean` | `false` | Prepare diff prompt without calling Gemini API or posting PR comments. |
| `GEMINI_API_KEY` *(secret)* | `secret` | *(required)* | Google AI API key. |
