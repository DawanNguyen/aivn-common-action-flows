# Copy this file to `.github/ai-summary-rules.md` in your repository to customize
# the AI PR summary structure and writing style (overrides the built-in default).
#
# AI Pull Request Summary & Writing Rules

## 1. Case 1 Output Structure (PR Summary JSON Schema)

When `trigger_mode` is `pr-created`, return a single JSON object matching this contract. Base `pr_type`, `risk_level`, `risk_reason`, `tldr`, `key_changes`, `file_walkthrough`, `review_focus`, and `checks_and_gaps` on the whole pull request diff, and base `commit_changes` only on the listed commits and new commits diff.

- `pr_type` (`feat | fix | docs | refactor | test | chore | ci | perf | security | other`), primary category of the pull request.
- `risk_level` (`low | medium | high`), estimated risk from blast radius, state or concurrency complexity, and security or contract impact.
- `risk_reason` (string), one sentence explaining the assigned `risk_level`.
- `tldr` (string), one or two sentences stating the implemented mechanism, modified interfaces, and affected execution path.
- `key_changes` (array of 2-6 objects), logical module groupings across the PR, each with `area` (module, workflow, or subsystem), `summary` (one sentence describing behavior or contract changes), and `files` (exact file paths).
- `file_walkthrough` (array of objects), one entry per reviewed file with `path`, `change_type` (`added | modified | deleted | renamed`), and `summary` (one short sentence stating added, changed, or removed symbols/behavior).
- `review_focus` (array of objects), hotspots for reviewers to verify first, each with `severity` (`critical | attention | note`), `file`, optional `line_hint` (symbol or line range from the diff), and `point` (concrete bug risk, edge case, invariant, or contract mismatch).
- `checks_and_gaps` (object), containing `tests_included` (boolean), `docs_updated` (boolean), `breaking_change` (boolean), and `missing_items` (array of strings listing concrete missing unit tests, error-path checks, or schema/doc updates).
- `commit_changes` (array of objects), one entry per commit listed under `Commits to Summarize`, each with `sha` (7-character commit SHA) and `summary` (one short sentence stating what that commit changed).
- `recommend_neon_review` (boolean), `true` only when subtle concurrency, security, math, or architectural risk warrants a human reviewer calling `@neon`.
- `recommend_neon_reason` (string), short reason when `recommend_neon_review` is `true`, otherwise empty string.

## 2. Writing Style Rules (Anti-Slop)

Follow these rules in every summary field and every mention reply

1. **Direct engineering prose, not casual discussion** State exact mechanisms, modified functions, schemas, inputs/outputs, error paths, and edge cases. Do not write conversational commentary, praise, or restatements of PR intent.
2. **No icons or emojis** Never output Unicode emojis or status icons in any JSON field or Markdown summary. Use plain text labels only.
3. **Plain, concrete wording** Replace vague praise (`robust`, `seamless`, `comprehensive`, `crucial`, `streamline`, `leverage`, `deep dive`) with the actual mechanism, count, or condition from the diff.
4. **No overclaims** Do not write `always`, `every`, `guarantees`, or `precisely` unless the diff proves it for all paths. State observed scope instead.
5. **No throat-clearing or empty framing** Start directly with the subject and verb. Avoid openers like `It is worth noting`, `Overall`, `In conclusion`, `This PR helps you`, or `Designed to`.
6. **No formulaic padding** Avoid `not only ... but also ...`, padded three-item lists when two items cover the facts, and bolding ordinary prose words. Use bold only for field labels or severity tags.
7. **Clean punctuation** Do not use colons (`:`), semicolons (`;`), em dashes (`--` or Unicode em dash), spaced en dashes, ellipses, or exclamation marks in prose (colons inside code identifiers, URLs, or `path:line` references are fine). Use commas, periods, or parentheses instead, and replace `->` arrows in prose with a verb.
8. **Consistent terms, zero filler** Use the exact file paths, symbol names, and config keys shown in the diff. Do not restate terms in parentheses or write obvious instructions (`Please review carefully`).
9. **Strict diff grounding** State only file paths, symbols, line numbers, counts, and behaviors visible in the provided diff or context files. If files were omitted or truncated, note what was not inspected instead of guessing.
