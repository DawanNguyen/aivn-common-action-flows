# Reuse Guide: `pr-summary`

Reusable GitHub Actions workflow (`DawanNguyen/aivn-common-action-flows/.github/workflows/pr-summary.yml@v1`) for automated Pull Request summaries and on-demand reviewer assistance powered by Google AI API: Gemini 3.5 Flash-Lite (`gemini-3.5-flash-lite`), Gemini 4 Hydrogen (`gemini-4-hydrogen`), and Gemini 4 Neon (`gemini-4-neon`).

## Workflow Graph

```mermaid
flowchart TD
    E1["Case 1: PR Created or Updated<br/>(opened / synchronize / ready_for_review / reopened)"] --> R["route-review"]
    E2["Case 2: User Mention<br/>(issue_comment / review_comment / review)"] --> R

    R -->|"Skipped (draft, fork, bot,<br/>unauthorized, or no mention)"| S["Skip cleanly (no API call)"]
    R -->|"Case 1: Auto Summary"| FL["ai-review<br/>Gemini 3.5 Flash-Lite"]
    R -->|"Case 2a: User calls Hydrogen"| H["ai-review<br/>Gemini 4 Hydrogen"]
    R -->|"Case 2b: User requires Neon"| N["ai-review<br/>Gemini 4 Neon"]

    FL --> P1["Post/Update Structured<br/>PR Summary Comment"]
    H --> P2["Post Hydrogen Reply Comment"]
    N --> P3["Post Deep Neon Review Comment"]
```

---

## Clear Rules & Model Policy

### 1. Trigger Cases & Model Selection

| Case | GitHub Event | Required Conditions | Model Used | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **Case 1: PR Created or Commit Pushed** | `pull_request` (`opened`, `synchronize`, `ready_for_review`, `reopened`) | Open PR, non-draft, same-repo, non-bot author, no `skip-ai-review` label | **Gemini 3.5 Flash-Lite** (`gemini-3.5-flash-lite`) | Keeps `Summary` and `Changes` grounded on the whole PR diff, and appends only the new push commits (`before..after`) to `Change Log` in the same comment |
| **Case 2a: User Calls Hydrogen** | `issue_comment` (`created` on PR), `pull_request_review_comment` (`created`), `pull_request_review` (`submitted`) | Authorized reviewer + comment contains `@hydrogen`, `@gemini-hydrogen`, `/review`, or `/ai-review` | **Gemini 4 Hydrogen** (`gemini-4-hydrogen`, `thinking=HIGH`) | On-demand follow-up review, inline Q&A, re-check after fixes |
| **Case 2b: User Requires Neon** | Same comment / review events as Case 2a | Authorized reviewer + comment explicitly contains `@neon`, `@gemini-neon`, `/review-neon`, `/deep-review`, or `/ai-review neon` | **Gemini 4 Neon** (`gemini-4-neon`, `thinking=HIGH`) | Deep verification: edge cases, concurrency/state bugs, security, architecture, and fix snippets |

### 2. Strict Precedence & Tie-Breaking Rules

1. **Never run before a pull request exists:** Raw `push` events without an open PR are always blocked. AI summaries and reviews require a valid open PR number.
2. **Whole-PR summary + incremental Change Log on pushes:** Top sections (`Summary`, `Changes`, `Review Focus`, `File Diff Manifest`, `Verification & Gaps`) always reflect the whole PR diff (`/pulls/{pr}/files`). When `pull_request` fires `synchronize`, the runner also fetches `/compare/{before}..{after}` so `Change Log` appends only the new commit-by-commit changes (falling back to PR commits if `before` was rewritten by a force-push).
3. **Hydrogen and Neon are never auto-called:** `pull_request` events (`opened`, `synchronize`, `ready_for_review`, `reopened`) always route exclusively to **Gemini 3.5 Flash-Lite** (`gemini-3.5-flash-lite`), even if the PR title or body mentions `@hydrogen` or `@neon`.
4. **Idempotent summary updates with Change Log history:** Case 1 updates its existing `<!-- aivn-ai-review:auto-summary -->` comment in place and appends each commit (`sha`, `event`, `title`, `summary`) to the `Change Log` table so reviewers can track changes over time.
5. **Neon wins on dual mention:** If a reviewer comment mentions both Neon and Hydrogen triggers, **Neon** runs once.
6. **No trigger = no run:** Plain PR discussion without a trigger token never calls Google AI API.
7. **Code blocks and bot loops are ignored:** Mentions inside Markdown inline code or fenced code blocks, comments from `[bot]` accounts, and comments containing `<!-- aivn-ai-review` are always skipped.

### 3. Summary Structure & Anti-Slop Writing Rules

- Built-in rules live in [actions/run-gemini-review/ai-summary-rules.md](../actions/run-gemini-review/ai-summary-rules.md).
- To customize for a repository, copy [templates/ai-summary-rules.md](../templates/ai-summary-rules.md) to `.github/ai-summary-rules.md` (or set `summary_rules_file`).
- Case 1 enforces `responseJsonSchema` (`PR_SUMMARY_SCHEMA`) and renders a single idempotent comment (`<!-- aivn-ai-review:auto-summary -->`) containing:
  - **Header:** `pr_type`, `risk_level`, and file/line `Scope` (without Model or Commit clutter).
  - **Sections:** Summary, Changes, Review Focus, collapsible File Diff Manifest, Verification & Gaps, optional `@neon` escalation hint when `recommend_neon_review` is `true`, and a cumulative per-commit Change Log table.
- All prose follows the anti-slop rules: concrete mechanisms and counts instead of marketing adjectives, no overclaims, no throat-clearing openers, no colons, semicolons, or em-dash tics in prose, and strict diff grounding.

### 4. Authorization, File Selection & Security Rules

1. **Reviewer-only gate (Case 2):** Only commenters whose `author_association` is in `allowed_associations` (default: `OWNER,MEMBER,COLLABORATOR`) can invoke mention reviews.
2. **Fork PR guard:** `allow_fork_prs: false` skips fork PRs in both the router and the runner before any Gemini API call.
3. **Choosing which files to scan:** Use `include_globs` (default `*`) and `exclude_globs` to filter PR diff files, `max_files` (`60`) / `max_diff_chars` (`120000`) to bound prompt size, and optional `context_files` for read-only repo files outside the PR diff.
4. **Secret hygiene:** `GEMINI_API_KEY` is sent only in the `x-goog-api-key` header and redacted from any error output.

---

## Step-by-Step Setup in Your Repository

1. Add repository secret **`GEMINI_API_KEY`** in **Settings → Secrets and variables → Actions**.
2. Copy [templates/caller-pr-summary.yml](../templates/caller-pr-summary.yml) into `.github/workflows/pr-summary.yml`.
3. *(Optional)* Copy [templates/ai-summary-rules.md](../templates/ai-summary-rules.md) to `.github/ai-summary-rules.md` to customize summary fields or writing style, and optionally add `.github/ai-review-rules.md` for repo-specific technical checks.

---

## Inputs & Secrets Reference

| Name | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `summary_model` | `string` | `"gemini-3.5-flash-lite"` | Model for automatic Case 1 summaries on PR creation and new commits. |
| `hydrogen_model` | `string` | `"gemini-4-hydrogen"` | Model triggered only when called by a reviewer (`@hydrogen`, `/review`). |
| `neon_model` | `string` | `"gemini-4-neon"` | Model triggered only when required by a reviewer (`@neon`, `/deep-review`). |
| `hydrogen_triggers` | `string` | `"@hydrogen,@gemini-hydrogen,/review,/ai-review"` | Comma-separated triggers for Gemini 4 Hydrogen. |
| `neon_triggers` | `string` | `"@neon,@gemini-neon,/review-neon,/deep-review"` | Comma-separated triggers for Gemini 4 Neon. |
| `allowed_associations` | `string` | `"OWNER,MEMBER,COLLABORATOR"` | GitHub `author_association` values allowed to trigger Case 2 mentions. |
| `skip_drafts` | `boolean` | `true` | Skip Case 1 auto-summary while PR is draft. |
| `skip_label` | `string` | `"skip-ai-review"` | Label that opts a PR out of Case 1 auto-summary. |
| `allow_fork_prs` | `boolean` | `false` | Allow fork PRs (keep `false` to protect `GEMINI_API_KEY`). |
| `include_globs` | `string` | `"*"` | Comma-separated globs selecting which PR files are reviewed. |
| `exclude_globs` | `string` | *(lockfiles, binaries, minified)* | Comma-separated globs excluded from diff review. |
| `context_files` | `string` | `""` | Optional relative repo files outside the PR diff included as read-only context. |
| `summary_rules_file` | `string` | `".github/ai-summary-rules.md"` | Optional repo override for built-in `ai-summary-rules.md`. |
| `repo_rules_file` | `string` | `".github/ai-review-rules.md"` | Optional repo file with technical review guidelines. |
| `hydrogen_thinking_level` | `string` | `"HIGH"` | Thinking level for Case 2a (Hydrogen mention). |
| `neon_thinking_level` | `string` | `"HIGH"` | Thinking level for Case 2b (Neon mention). |
| `max_diff_chars` | `number` | `120000` | Maximum diff characters sent to Google AI API. |
| `max_files` | `number` | `60` | Maximum number of changed files sent to Google AI API. |
| `custom_instructions` | `string` | `""` | Extra prompt instructions from caller workflow. |
| `review_language` | `string` | `"English"` | Output language for PR summaries and reviews. |
| `dry_run` | `boolean` | `false` | Prepare diff prompt without calling Gemini API or posting PR comments. |
| `GEMINI_API_KEY` *(secret)* | `secret` | *(required)* | Google AI API key. |
