#!/usr/bin/env python3
"""Evaluate PR AI review routing rules for Gemini 4 Hydrogen and Gemini 4 Neon.

Routing & Model Policy:
  Case 1 (PR Created or New Commit Pushed -> Summary):
    - Events: `pull_request` with action in {opened, synchronize, ready_for_review, reopened}
    - Model: ALWAYS Gemini 3.5 Flash-Lite (`gemini-3.5-flash-lite`).
      NEVER auto-calls Gemini 4 Hydrogen or Gemini 4 Neon.
    - Guards: open PR, non-draft (unless skip_drafts=false), same-repo (unless allow_fork_prs=true),
      non-bot author, and no opt-out label (`skip-ai-review`).

  Case 2 (Reviewer Mention / Required):
    - Events: `issue_comment` (created on PR), `pull_request_review_comment` (created),
      `pull_request_review` (submitted)
    - Authorization: commenter `author_association` must be in `allowed_associations`
      (default: OWNER, MEMBER, COLLABORATOR) and commenter must not be a bot.
    - Model selection (user-called only):
      * Gemini 4 Neon (`gemini-4-neon`): ONLY when explicitly requested via a Neon trigger
        (e.g. `@neon`, `@gemini-neon`, `/review-neon`, `/deep-review`, `/ai-review neon`).
        Takes precedence if both Neon and Hydrogen are mentioned in the same comment.
      * Gemini 4 Hydrogen (`gemini-4-hydrogen`): ONLY when explicitly called via a Hydrogen trigger
        (e.g. `@hydrogen`, `@gemini-hydrogen`, `/review`, `/ai-review`).
      * No trigger present -> skipped cleanly (no API call).
"""

from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import dataclass
from typing import Any

VALID_THINKING_LEVELS = {"LOW", "MEDIUM", "HIGH", "XHIGH"}
PR_SUMMARY_ACTIONS = {"opened", "synchronize", "ready_for_review", "reopened"}
AI_MARKER_PREFIX = "<!-- aivn-ai-review"
FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")


@dataclass(frozen=True)
class RoutingDecision:
    should_run: bool
    trigger_mode: str  # pr-created | reviewer-mention | manual | skipped
    model: str
    model_tier: str  # flash-lite | hydrogen | neon | ""
    thinking_level: str
    pr_number: str
    event_action: str
    before_sha: str
    after_sha: str
    reviewer_login: str
    reviewer_prompt: str
    comment_id: str
    comment_kind: str  # issue_comment | review_comment | review | none
    comment_context: str
    reason: str


def parse_bool(raw: str) -> bool:
    return raw.strip().lower() in ("1", "true", "yes", "on")


def parse_csv(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def normalize_thinking_level(raw: str, default: str = "HIGH") -> str:
    candidate = raw.strip().upper()
    return candidate if candidate in VALID_THINKING_LEVELS else default


def strip_code_blocks(text: str) -> str:
    """Remove Markdown fenced and inline code so example mentions do not trigger reviews."""
    without_fenced = FENCED_CODE_RE.sub(" ", text)
    return INLINE_CODE_RE.sub(" ", without_fenced)


def _compile_token_pattern(token: str) -> re.Pattern[str]:
    escaped = re.escape(token.strip())
    # Match token on non-identifier boundaries so `@neon` does not match `@neon2` or `foo@neon`.
    return re.compile(rf"(?<![\w/@-]){escaped}(?![\w-])", re.IGNORECASE)


def extract_mention(
    body: str,
    *,
    hydrogen_triggers: list[str],
    neon_triggers: list[str],
) -> tuple[str | None, str]:
    """Return (tier, extracted_prompt) where tier is 'neon', 'hydrogen', or None.

    Neon always takes precedence when both tiers appear in the same comment.
    Also recognizes `/ai-review neon` / `/review neon` style explicit Neon calls.
    """
    if not body or not body.strip():
        return None, ""

    searchable = strip_code_blocks(body)

    # Check explicit `/ai-review neon` or `/review neon` first, plus configured Neon triggers.
    explicit_neon_subcmd = re.compile(
        r"(?<![\w/@-])/(?:ai-review|review)\s+neon(?![\w-])",
        re.IGNORECASE,
    )
    neon_matched = bool(explicit_neon_subcmd.search(searchable))
    neon_patterns = [_compile_token_pattern(tok) for tok in sorted(neon_triggers, key=len, reverse=True)]
    if any(p.search(searchable) for p in neon_patterns):
        neon_matched = True

    hydrogen_patterns = [
        _compile_token_pattern(tok) for tok in sorted(hydrogen_triggers, key=len, reverse=True)
    ]
    hydrogen_matched = any(p.search(searchable) for p in hydrogen_patterns)

    if not neon_matched and not hydrogen_matched:
        return None, ""

    tier = "neon" if neon_matched else "hydrogen"

    # Strip matched command/mention tokens from the original body to form clean reviewer instructions.
    cleaned = explicit_neon_subcmd.sub(" ", body)
    for pattern in neon_patterns + hydrogen_patterns:
        cleaned = pattern.sub(" ", cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return tier, cleaned


def _is_bot_user(user: dict[str, Any] | None) -> bool:
    if not isinstance(user, dict):
        return False
    user_type = str(user.get("type", "")).strip().lower()
    login = str(user.get("login", "")).strip().lower()
    return user_type == "bot" or login.endswith("[bot]")


def _skipped(reason: str, *, pr_number: str = "", comment_kind: str = "none") -> RoutingDecision:
    return RoutingDecision(
        should_run=False,
        trigger_mode="skipped",
        model="",
        model_tier="",
        thinking_level="",
        pr_number=pr_number,
        event_action="",
        before_sha="",
        after_sha="",
        reviewer_login="",
        reviewer_prompt="",
        comment_id="",
        comment_kind=comment_kind,
        comment_context="",
        reason=reason,
    )


def evaluate_routing(
    *,
    event_name: str,
    event_action: str,
    payload: dict[str, Any],
    repository: str,
    summary_model: str = "gemini-3.5-flash-lite",
    hydrogen_model: str = "gemini-4-hydrogen",
    neon_model: str = "gemini-4-neon",
    hydrogen_triggers: list[str] | None = None,
    neon_triggers: list[str] | None = None,
    allowed_associations: list[str] | None = None,
    skip_drafts: bool = True,
    skip_label: str = "skip-ai-review",
    allow_fork_prs: bool = False,
    hydrogen_thinking_level: str = "HIGH",
    neon_thinking_level: str = "HIGH",
    manual_pr_number: str = "",
    manual_model: str = "flash-lite",
    manual_prompt: str = "",
) -> RoutingDecision:
    """Evaluate routing rules and return a RoutingDecision."""
    h_triggers = hydrogen_triggers or ["@hydrogen", "@gemini-hydrogen", "/review", "/ai-review"]
    n_triggers = neon_triggers or ["@neon", "@gemini-neon", "/review-neon", "/deep-review"]
    allowed_assoc = {a.upper() for a in (allowed_associations or ["OWNER", "MEMBER", "COLLABORATOR"])}

    ev = event_name.strip()
    action = event_action.strip().lower()

    if ev == "push":
        return _skipped("Skipped: push events before or outside a pull request are never reviewed.")

    # Manual workflow_dispatch trigger (for team testing / ad-hoc runs)
    if ev == "workflow_dispatch":
        pr_num = manual_pr_number.strip().lstrip("#")
        if not pr_num.isdigit():
            return _skipped(f"Skipped: invalid or empty workflow_dispatch pr_number `{manual_pr_number}`.")
        requested_tier = manual_model.strip().lower()
        if requested_tier == "neon":
            tier = "neon"
            model_id = neon_model
            thinking = normalize_thinking_level(neon_thinking_level, "HIGH")
        elif requested_tier == "hydrogen":
            tier = "hydrogen"
            model_id = hydrogen_model
            thinking = normalize_thinking_level(hydrogen_thinking_level, "HIGH")
        else:
            tier = "flash-lite"
            model_id = summary_model
            thinking = ""
        actor = str(payload.get("sender", {}).get("login", "") or os.environ.get("GITHUB_ACTOR", ""))
        return RoutingDecision(
            should_run=True,
            trigger_mode="manual",
            model=model_id,
            model_tier=tier,
            thinking_level=thinking,
            pr_number=pr_num,
            event_action="manual",
            before_sha="",
            after_sha="",
            reviewer_login=actor,
            reviewer_prompt=manual_prompt.strip(),
            comment_id="",
            comment_kind="none",
            comment_context="",
            reason=f"Manual workflow_dispatch review on PR #{pr_num} using {model_id} (thinking={thinking}).",
        )

    # Case 1: Pull Request Created or Updated (opened, synchronize, ready_for_review, reopened) -> ALWAYS Flash-Lite
    if ev == "pull_request":
        pr = payload.get("pull_request")
        if not isinstance(pr, dict):
            return _skipped("Skipped: missing `pull_request` object in event payload.")

        pr_num = str(pr.get("number", "")).strip()
        if not pr_num.isdigit():
            return _skipped("Skipped: missing or invalid pull request number.")
        if action not in PR_SUMMARY_ACTIONS:
            return _skipped(
                f"Skipped: pull_request action `{action or 'unknown'}` is not in {sorted(PR_SUMMARY_ACTIONS)}.",
                pr_number=pr_num,
            )

        if str(pr.get("state", "open")).lower() != "open":
            return _skipped(f"Skipped: PR #{pr_num} is not open.", pr_number=pr_num)

        if skip_drafts and bool(pr.get("draft", False)):
            return _skipped(
                f"Skipped: PR #{pr_num} is a draft (will auto-review when marked ready_for_review).",
                pr_number=pr_num,
            )

        head_repo = str((pr.get("head") or {}).get("repo", {}).get("full_name", "")).strip()
        if not allow_fork_prs and (not head_repo or head_repo.lower() != repository.lower()):
            return _skipped(
                f"Skipped: PR #{pr_num} originates from fork `{head_repo or 'unknown'}` (`allow_fork_prs=false`).",
                pr_number=pr_num,
            )

        pr_user = pr.get("user")
        if _is_bot_user(pr_user):
            login = str((pr_user or {}).get("login", "bot"))
            return _skipped(f"Skipped: PR #{pr_num} authored by bot `{login}`.", pr_number=pr_num)

        if skip_label:
            labels = [str(lbl.get("name", "")).strip().lower() for lbl in pr.get("labels", []) if isinstance(lbl, dict)]
            if skip_label.strip().lower() in labels:
                return _skipped(
                    f"Skipped: PR #{pr_num} carries opt-out label `{skip_label}`.",
                    pr_number=pr_num,
                )

        author_login = str((pr_user or {}).get("login", "")).strip()
        before_sha = str(payload.get("before", "")).strip()
        after_sha = str(payload.get("after") or (pr.get("head") or {}).get("sha", "")).strip()
        return RoutingDecision(
            should_run=True,
            trigger_mode="pr-created",
            model=summary_model,
            model_tier="flash-lite",
            thinking_level="",
            pr_number=pr_num,
            event_action=action,
            before_sha=before_sha,
            after_sha=after_sha,
            reviewer_login=author_login,
            reviewer_prompt="",
            comment_id="",
            comment_kind="none",
            comment_context="",
            reason=(
                f"Case 1 (PR {action}): routed PR #{pr_num} to Gemini 3.5 Flash-Lite ({summary_model}); "
                "Hydrogen and Neon only run on explicit user call."
            ),
        )

    # Case 2: Reviewer Mention / Command on PR comment, inline review comment, or review submission
    if ev in ("issue_comment", "pull_request_review_comment", "pull_request_review"):
        if ev == "pull_request_review":
            expected_action = "submitted"
            target_obj = payload.get("review")
            comment_kind = "review"
        elif ev == "pull_request_review_comment":
            expected_action = "created"
            target_obj = payload.get("comment")
            comment_kind = "review_comment"
        else:
            expected_action = "created"
            target_obj = payload.get("comment")
            comment_kind = "issue_comment"

        if action != expected_action:
            return _skipped(
                f"Skipped: {ev} action `{action or 'unknown'}` ignored (only `{expected_action}` triggers review).",
                comment_kind=comment_kind,
            )

        if not isinstance(target_obj, dict):
            return _skipped(f"Skipped: missing comment/review payload for `{ev}`.", comment_kind=comment_kind)

        # Determine PR number and validate PR status
        pr_obj = payload.get("pull_request")
        issue_obj = payload.get("issue")

        if ev == "issue_comment":
            if not isinstance(issue_obj, dict) or not isinstance(issue_obj.get("pull_request"), dict):
                return _skipped("Skipped: issue_comment is on an Issue, not a Pull Request.", comment_kind=comment_kind)
            pr_num = str(issue_obj.get("number", "")).strip()
            pr_state = str(issue_obj.get("state", "open")).lower()
        else:
            if not isinstance(pr_obj, dict):
                return _skipped(f"Skipped: missing pull_request object in `{ev}`.", comment_kind=comment_kind)
            pr_num = str(pr_obj.get("number", "")).strip()
            pr_state = str(pr_obj.get("state", "open")).lower()

        if pr_state != "open":
            return _skipped(
                f"Skipped: PR #{pr_num} is `{pr_state}` (not open).",
                pr_number=pr_num,
                comment_kind=comment_kind,
            )

        if isinstance(pr_obj, dict) and not allow_fork_prs:
            head_repo = str((pr_obj.get("head") or {}).get("repo", {}).get("full_name", "")).strip()
            if not head_repo or head_repo.lower() != repository.lower():
                return _skipped(
                    f"Skipped: PR #{pr_num} is from fork `{head_repo or 'unknown'}` (`allow_fork_prs=false`).",
                    pr_number=pr_num,
                    comment_kind=comment_kind,
                )

        commenter = target_obj.get("user")
        commenter_login = str((commenter or {}).get("login", "")).strip()
        if _is_bot_user(commenter):
            return _skipped(
                f"Skipped: comment authored by bot `{commenter_login or 'bot'}`.",
                pr_number=pr_num,
                comment_kind=comment_kind,
            )

        body = str(target_obj.get("body") or "")
        if AI_MARKER_PREFIX in body:
            return _skipped(
                "Skipped: comment contains AI review self-marker (loop guard).",
                pr_number=pr_num,
                comment_kind=comment_kind,
            )

        tier, reviewer_prompt = extract_mention(
            body,
            hydrogen_triggers=h_triggers,
            neon_triggers=n_triggers,
        )
        if tier is None:
            return _skipped(
                f"Skipped: comment on PR #{pr_num} does not mention Hydrogen or Neon triggers.",
                pr_number=pr_num,
                comment_kind=comment_kind,
            )

        assoc = str(target_obj.get("author_association", "NONE")).strip().upper()
        if assoc not in allowed_assoc:
            return _skipped(
                f"Skipped: commenter `{commenter_login}` has association `{assoc}` "
                f"(required: {', '.join(sorted(allowed_assoc))}).",
                pr_number=pr_num,
                comment_kind=comment_kind,
            )

        model_id = neon_model if tier == "neon" else hydrogen_model
        thinking = (
            normalize_thinking_level(neon_thinking_level, "HIGH")
            if tier == "neon"
            else normalize_thinking_level(hydrogen_thinking_level, "HIGH")
        )
        comment_id = str(target_obj.get("id", "")).strip()

        context_lines: list[str] = []
        if ev == "pull_request_review_comment":
            file_path = str(target_obj.get("path", "")).strip()
            line = target_obj.get("line") or target_obj.get("original_line") or ""
            diff_hunk = str(target_obj.get("diff_hunk", "")).strip()
            if file_path:
                loc = f"{file_path}:{line}" if line else file_path
                context_lines.append(f"Inline review location: {loc}")
            if diff_hunk:
                context_lines.append(f"Diff hunk:\n```diff\n{diff_hunk}\n```")

        return RoutingDecision(
            should_run=True,
            trigger_mode="reviewer-mention",
            model=model_id,
            model_tier=tier,
            thinking_level=thinking,
            pr_number=pr_num,
            event_action=action,
            before_sha="",
            after_sha="",
            reviewer_login=commenter_login,
            reviewer_prompt=reviewer_prompt,
            comment_id=comment_id,
            comment_kind=comment_kind,
            comment_context="\n".join(context_lines),
            reason=(
                f"Case 2 (Reviewer @{commenter_login} requested {tier}): "
                f"routed PR #{pr_num} to {model_id} (thinking={thinking})."
            ),
        )

    return _skipped(f"Skipped: unsupported event `{ev}`.")


def write_github_output(decision: RoutingDecision) -> None:
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if not gh_out:
        return

    fields = {
        "should_run": "true" if decision.should_run else "false",
        "trigger_mode": decision.trigger_mode,
        "model": decision.model,
        "model_tier": decision.model_tier,
        "thinking_level": decision.thinking_level,
        "pr_number": decision.pr_number,
        "event_action": decision.event_action,
        "before_sha": decision.before_sha,
        "after_sha": decision.after_sha,
        "reviewer_login": decision.reviewer_login,
        "reviewer_prompt": decision.reviewer_prompt,
        "comment_id": decision.comment_id,
        "comment_kind": decision.comment_kind,
        "comment_context": decision.comment_context,
        "reason": decision.reason,
    }
    with open(gh_out, "a", encoding="utf-8") as fh:
        for key, value in fields.items():
            if "\n" in value or "\r" in value:
                delim = f"EOF_{secrets.token_hex(8)}"
                fh.write(f"{key}<<{delim}\n{value}\n{delim}\n")
            else:
                fh.write(f"{key}={value}\n")


def write_summary(decision: RoutingDecision) -> None:
    lines = [
        "## AI PR Review Router",
        "",
        f"- **Run AI Review:** `{'yes' if decision.should_run else 'no'}`",
        f"- **Trigger Mode:** `{decision.trigger_mode}`",
        f"- **Pull Request:** `{('#' + decision.pr_number) if decision.pr_number else '(none)'}`",
        f"- **Model:** `{decision.model or '(none)'}` (`{decision.model_tier or '-'}`)",
        f"- **Thinking Level:** `{decision.thinking_level or '-'}`",
        f"- **Details:** {decision.reason}",
    ]
    text = "\n".join(lines) + "\n"
    print(text)

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(text)


def load_event_payload() -> dict[str, Any]:
    raw_payload = os.environ.get("INPUT_EVENT_PAYLOAD_JSON", "").strip()
    if raw_payload:
        try:
            payload = json.loads(raw_payload)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"ERROR: Failed to parse INPUT_EVENT_PAYLOAD_JSON: {exc}") from exc
    else:
        event_path = os.environ.get("GITHUB_EVENT_PATH", "").strip()
        if event_path:
            try:
                with open(event_path, "r", encoding="utf-8") as fh:
                    payload = json.load(fh)
            except (OSError, json.JSONDecodeError) as exc:
                raise SystemExit(f"ERROR: Failed to read GITHUB_EVENT_PATH `{event_path}`: {exc}") from exc
        else:
            payload = {}

    if not isinstance(payload, dict):
        raise SystemExit("ERROR: Event payload must decode to a JSON object.")
    return payload


def main() -> int:
    payload = load_event_payload()

    decision = evaluate_routing(
        event_name=os.environ.get("INPUT_EVENT_NAME", ""),
        event_action=os.environ.get("INPUT_EVENT_ACTION", ""),
        payload=payload,
        repository=os.environ.get("INPUT_REPOSITORY", ""),
        summary_model=os.environ.get("INPUT_SUMMARY_MODEL", "gemini-3.5-flash-lite").strip()
        or "gemini-3.5-flash-lite",
        hydrogen_model=os.environ.get("INPUT_HYDROGEN_MODEL", "gemini-4-hydrogen").strip() or "gemini-4-hydrogen",
        neon_model=os.environ.get("INPUT_NEON_MODEL", "gemini-4-neon").strip() or "gemini-4-neon",
        hydrogen_triggers=parse_csv(os.environ.get("INPUT_HYDROGEN_TRIGGERS", "")),
        neon_triggers=parse_csv(os.environ.get("INPUT_NEON_TRIGGERS", "")),
        allowed_associations=parse_csv(os.environ.get("INPUT_ALLOWED_ASSOCIATIONS", "")),
        skip_drafts=parse_bool(os.environ.get("INPUT_SKIP_DRAFTS", "true")),
        skip_label=os.environ.get("INPUT_SKIP_LABEL", "skip-ai-review").strip(),
        allow_fork_prs=parse_bool(os.environ.get("INPUT_ALLOW_FORK_PRS", "false")),
        hydrogen_thinking_level=os.environ.get("INPUT_HYDROGEN_THINKING_LEVEL", "HIGH"),
        neon_thinking_level=os.environ.get("INPUT_NEON_THINKING_LEVEL", "HIGH"),
        manual_pr_number=os.environ.get("INPUT_MANUAL_PR_NUMBER", ""),
        manual_model=os.environ.get("INPUT_MANUAL_MODEL", "flash-lite"),
        manual_prompt=os.environ.get("INPUT_MANUAL_PROMPT", ""),
    )

    write_github_output(decision)
    write_summary(decision)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
