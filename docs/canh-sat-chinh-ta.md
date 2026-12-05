# `@CanhSatChinhTa` Flow (`canh-sat-chinh-ta`)

Reusable GitHub Actions workflow that invokes Gemini 4 Hydrogen (`gemini-4-hydrogen`, `thinkingLevel=HIGH`) when an authorized contributor calls `@CanhSatChinhTa` or `/canh-sat-chinh-ta` on a pull request.

## What It Checks

`@CanhSatChinhTa` inspects the pull request title, description, and changed text (Markdown, LaTeX, documentation, comments, docstrings, and UI copy) for two categories:

1. **Grammar and spelling (English and Vietnamese):** typos, missing or misplaced Vietnamese diacritics, punctuation issues, agreement errors, and awkward wording.
2. **AI slop terms (English `P0`-`P10` and Vietnamese `V1`-`V8`):** inflated claims, filler phrasing, formulaic transitions, over-bolded lists, and AI cliches defined in [ai-slop-rules.md](./ai-slop-rules.md). This includes leftover chat text, unfilled placeholders, and unnamed authority.

Semicolons and colons in document text are reported as `Warning (punctuation)`, with exemptions listed under `P7`. A model reads the rules and posts a comment, so no finding fails a check and some matches can be missed. The flow does not verify references or DOIs.

## Caller Setup

Copy [templates/caller-canh-sat-chinh-ta.yml](../templates/caller-canh-sat-chinh-ta.yml) into `.github/workflows/canh-sat-chinh-ta.yml` in your repository and configure `GEMINI_API_KEY` in repository Actions secrets.

```yaml
on:
  issue_comment:
    types: [created]
  pull_request_review_comment:
    types: [created]
  pull_request_review:
    types: [submitted]
  workflow_dispatch:
    inputs:
      pr_number:
        description: "Pull request number to check"
        required: true
        type: string
      reviewer_prompt:
        description: "Optional focus instructions"
        required: false
        default: ""
        type: string

permissions:
  contents: read
  pull-requests: write
  issues: write

jobs:
  canh-sat-chinh-ta:
    name: canh-sat-chinh-ta
    if: >-
      github.event_name == 'workflow_dispatch' ||
      (github.event_name == 'issue_comment' &&
       github.event.issue.pull_request &&
       github.event.comment.user.type != 'Bot') ||
      (github.event_name == 'pull_request_review_comment' &&
       github.event.comment.user.type != 'Bot') ||
      (github.event_name == 'pull_request_review' &&
       github.event.review.user.type != 'Bot' &&
       github.event.review.body != '')
    uses: DawanNguyen/aivn-common-action-flows/.github/workflows/canh-sat-chinh-ta.yml@v1
    with:
      hydrogen_model: gemini-4-hydrogen
      canh_sat_triggers: "@CanhSatChinhTa,/canh-sat-chinh-ta"
      allowed_associations: "OWNER,MEMBER,COLLABORATOR"
      hydrogen_thinking_level: HIGH
      manual_pr_number: ${{ github.event.inputs.pr_number || '' }}
      manual_prompt: ${{ github.event.inputs.reviewer_prompt || '' }}
    secrets: inherit
```

## Trigger & Authorization Guards

1. Never triggers on raw `push` events outside an open PR.
2. Only matches `@CanhSatChinhTa` or `/canh-sat-chinh-ta` outside fenced or inline Markdown code blocks.
3. Only `OWNER`, `MEMBER`, or `COLLABORATOR` comments (non-bot) can invoke `gemini-4-hydrogen`.
4. Fork PRs are blocked by default (`allow_fork_prs: false`) to protect `GEMINI_API_KEY`.

## Updating the Bilingual AI Slop Rules

- Edit [docs/ai-slop-rules.md](./ai-slop-rules.md) (and keep `actions/run-gemini-review/ai-slop-rules.md` matching) to add or refine patterns for all repositories using `@v1`.
- For single-repo rules, add `.github/ai-slop-rules.md` in that repository to override the default list.
