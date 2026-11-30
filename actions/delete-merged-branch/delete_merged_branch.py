#!/usr/bin/env python3
"""Safely delete a merged PR's dev branch after merge into the target base branch.

Guards enforced before sending DELETE to GitHub's Git Refs API:
  1. PR must actually be merged (`pr_merged=true`), never merely closed.
  2. Base branch must match `target_base_branch` (default: `main`).
  3. Head repository must match base repository (fork PRs are skipped cleanly).
  4. Head branch must not equal the base branch or match any `protected_branches`
     pattern (e.g. `main,master,develop,release/*`).
  5. When `allowed_prefixes` is non-empty, head branch must start with one of
     the configured prefixes (e.g. `feat/,fix/,docs/,chore/,refactor/,test/`).
  6. Already-deleted branches (HTTP 404/422) succeed cleanly so this works
     smoothly even if GitHub's "Automatically delete head branches" is enabled.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable


def parse_bool(raw: str) -> bool:
    return raw.strip().lower() in ("1", "true", "yes", "on")


def parse_csv(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def sanitize_output(text: str, secrets: list[str]) -> str:
    cleaned = text
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "***")
    return cleaned


def is_protected_branch(branch: str, base_branch: str, protected_patterns: list[str]) -> bool:
    if not branch or branch == base_branch:
        return True
    for pattern in protected_patterns:
        if fnmatch.fnmatchcase(branch, pattern):
            return True
    return False


def evaluate_branch_deletion(
    *,
    pr_merged: bool,
    base_branch: str,
    target_base_branch: str,
    head_branch: str,
    repository: str,
    head_repo: str,
    protected_patterns: list[str],
    allowed_prefixes: list[str],
) -> tuple[bool, str]:
    """Return (should_delete, reason)."""
    if not pr_merged:
        return False, "Skipped: pull request was closed without merging."

    if not target_base_branch:
        return False, "Skipped: target_base_branch is empty."

    if base_branch != target_base_branch:
        return (
            False,
            f"Skipped: PR base branch `{base_branch}` does not match target `{target_base_branch}`.",
        )

    if not repository or not head_repo or head_repo.lower() != repository.lower():
        return (
            False,
            f"Skipped: PR head repo `{head_repo or 'unknown'}` differs from `{repository or 'unknown'}` (fork PR).",
        )

    if not head_branch:
        return False, "Skipped: PR head branch name is empty."

    if is_protected_branch(head_branch, target_base_branch, protected_patterns):
        return False, f"Skipped: branch `{head_branch}` is protected and will not be deleted."

    if allowed_prefixes and not any(head_branch.startswith(prefix) for prefix in allowed_prefixes):
        allowed_str = ", ".join(f"`{p}`" for p in allowed_prefixes)
        return (
            False,
            f"Skipped: branch `{head_branch}` does not match allowed prefixes ({allowed_str}).",
        )

    return True, f"Eligible for deletion: `{head_branch}` was merged into `{target_base_branch}`."


def build_delete_ref_url(api_url: str, repository: str, head_branch: str) -> str:
    base = api_url.rstrip("/")
    encoded_branch = urllib.parse.quote(head_branch, safe="/")
    return f"{base}/repos/{repository}/git/refs/heads/{encoded_branch}"


def _default_http_delete(url: str, token: str, timeout: float = 15.0) -> tuple[int, str]:
    req = urllib.request.Request(
        url,
        method="DELETE",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "aivn-common-action-flows-delete-merged-branch/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, body
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return exc.code, body


def write_github_output(outputs: dict[str, str]) -> None:
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if not gh_out:
        return
    with open(gh_out, "a", encoding="utf-8") as fh:
        for key, value in outputs.items():
            clean_val = value.replace("\r", " ").replace("\n", " ")
            fh.write(f"{key}={clean_val}\n")


def write_summary(
    *,
    pr_number: str,
    head_branch: str,
    base_branch: str,
    status: str,
    reason: str,
    dry_run: bool,
) -> None:
    title = "## Delete Merged Branch (Dry Run)" if dry_run else "## Delete Merged Branch"
    pr_label = f"#{pr_number}" if pr_number else "(unknown)"
    lines = [
        title,
        "",
        f"- **Pull Request:** `{pr_label}`",
        f"- **Merged Branch:** `{head_branch or '(none)'}` → `{base_branch or '(none)'}`",
        f"- **Result:** {status}",
        f"- **Details:** {reason}",
    ]
    text = "\n".join(lines) + "\n"
    print(text)

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(text)


def delete_merged_branch(
    *,
    repository: str,
    head_repo: str,
    head_branch: str,
    base_branch: str,
    target_base_branch: str,
    pr_merged: bool,
    pr_number: str,
    protected_patterns: list[str],
    allowed_prefixes: list[str],
    github_token: str,
    api_url: str = "https://api.github.com",
    dry_run: bool = False,
    http_delete: Callable[[str, str], tuple[int, str]] | None = None,
) -> tuple[int, bool, str]:
    """Execute guarded branch deletion. Returns (exit_code, deleted, reason)."""
    should_delete, reason = evaluate_branch_deletion(
        pr_merged=pr_merged,
        base_branch=base_branch,
        target_base_branch=target_base_branch,
        head_branch=head_branch,
        repository=repository,
        head_repo=head_repo,
        protected_patterns=protected_patterns,
        allowed_prefixes=allowed_prefixes,
    )

    if not should_delete:
        write_summary(
            pr_number=pr_number,
            head_branch=head_branch,
            base_branch=base_branch,
            status="Skipped",
            reason=reason,
            dry_run=dry_run,
        )
        return 0, False, reason

    if dry_run:
        msg = f"Would delete branch `{head_branch}` in `{repository}` (`dry_run=true`)."
        write_summary(
            pr_number=pr_number,
            head_branch=head_branch,
            base_branch=base_branch,
            status="Dry run (not deleted)",
            reason=msg,
            dry_run=True,
        )
        return 0, False, msg

    if not github_token:
        raise SystemExit("ERROR: Missing GitHub token (`GITHUB_TOKEN`) required to delete branch.")

    url = build_delete_ref_url(api_url, repository, head_branch)
    sender = http_delete or _default_http_delete
    status_code, body = sender(url, github_token)
    clean_body = sanitize_output(body, [github_token])

    if status_code == 204:
        msg = f"Deleted branch `{head_branch}` from `{repository}` after merge into `{target_base_branch}`."
        write_summary(
            pr_number=pr_number,
            head_branch=head_branch,
            base_branch=base_branch,
            status="Deleted",
            reason=msg,
            dry_run=False,
        )
        return 0, True, msg

    # GitHub returns 422 ("Reference does not exist") or 404 when the branch was already deleted.
    if status_code in (404, 422):
        detail = ""
        try:
            detail = str(json.loads(clean_body).get("message", ""))
        except json.JSONDecodeError:
            detail = clean_body.strip()
        if status_code == 404 or "reference does not exist" in detail.lower():
            msg = f"Branch `{head_branch}` was already deleted (HTTP {status_code})."
            write_summary(
                pr_number=pr_number,
                head_branch=head_branch,
                base_branch=base_branch,
                status="Already deleted",
                reason=msg,
                dry_run=False,
            )
            return 0, False, msg

    raise SystemExit(
        f"ERROR: Failed to delete branch `{head_branch}` (HTTP {status_code}): {clean_body.strip()}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Delete a merged PR's dev branch after merge to main.")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--head-repo", required=True)
    parser.add_argument("--head-branch", required=True)
    parser.add_argument("--base-branch", required=True)
    parser.add_argument("--target-base-branch", default="main")
    parser.add_argument("--pr-merged", required=True)
    parser.add_argument("--pr-number", default="")
    parser.add_argument("--protected-branches", default="main,master,develop,release/*")
    parser.add_argument("--allowed-prefixes", default="")
    parser.add_argument("--api-url", default=os.environ.get("GITHUB_API_URL", "https://api.github.com"))
    parser.add_argument("--dry-run", default="false")
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    rc, deleted, reason = delete_merged_branch(
        repository=args.repository.strip(),
        head_repo=args.head_repo.strip(),
        head_branch=args.head_branch.strip(),
        base_branch=args.base_branch.strip(),
        target_base_branch=args.target_base_branch.strip(),
        pr_merged=parse_bool(args.pr_merged),
        pr_number=args.pr_number.strip(),
        protected_patterns=parse_csv(args.protected_branches),
        allowed_prefixes=parse_csv(args.allowed_prefixes),
        github_token=token,
        api_url=args.api_url.strip(),
        dry_run=parse_bool(args.dry_run),
    )
    write_github_output({"deleted": "true" if deleted else "false", "reason": reason})
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
