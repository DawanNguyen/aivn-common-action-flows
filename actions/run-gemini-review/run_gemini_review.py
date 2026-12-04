#!/usr/bin/env python3
"""Fetch PR diff via GitHub API, resolve model tier, run Gemini API, and post summary/review."""

from __future__ import annotations

import fnmatch
import json
import os
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

AUTO_SUMMARY_MARKER = "<!-- aivn-ai-review:auto-summary -->"
LEGACY_AUTO_HYDROGEN_MARKER = "<!-- aivn-ai-review:auto-hydrogen -->"
MENTION_MARKER_PREFIX = "<!-- aivn-ai-review:mention-"
DEFAULT_EXCLUDE_GLOBS = (
    "*.lock,package-lock.json,pnpm-lock.yaml,yarn.lock,poetry.lock,uv.lock,"
    "*.min.js,*.min.css,*.pdf,*.epub,*.png,*.jpg,*.jpeg,*.gif,*.webp,*.ico,*.woff*,*.ttf"
)
VALID_THINKING_LEVELS = {"LOW", "MEDIUM", "HIGH", "XHIGH"}

PR_SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": [
        "pr_type",
        "risk_level",
        "risk_reason",
        "tldr",
        "key_changes",
        "file_walkthrough",
        "review_focus",
        "checks_and_gaps",
        "recommend_neon_review",
    ],
    "properties": {
        "pr_type": {
            "type": "string",
            "enum": ["feat", "fix", "docs", "refactor", "test", "chore", "ci", "perf", "security", "other"],
        },
        "risk_level": {
            "type": "string",
            "enum": ["low", "medium", "high"],
        },
        "risk_reason": {"type": "string"},
        "tldr": {"type": "string"},
        "key_changes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["area", "summary", "files"],
                "properties": {
                    "area": {"type": "string"},
                    "summary": {"type": "string"},
                    "files": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "file_walkthrough": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["path", "change_type", "summary"],
                "properties": {
                    "path": {"type": "string"},
                    "change_type": {"type": "string", "enum": ["added", "modified", "deleted", "renamed"]},
                    "summary": {"type": "string"},
                },
            },
        },
        "review_focus": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["severity", "file", "point"],
                "properties": {
                    "severity": {"type": "string", "enum": ["critical", "attention", "note"]},
                    "file": {"type": "string"},
                    "line_hint": {"type": "string"},
                    "point": {"type": "string"},
                },
            },
        },
        "checks_and_gaps": {
            "type": "object",
            "required": ["tests_included", "docs_updated", "breaking_change", "missing_items"],
            "properties": {
                "tests_included": {"type": "boolean"},
                "docs_updated": {"type": "boolean"},
                "breaking_change": {"type": "boolean"},
                "missing_items": {"type": "array", "items": {"type": "string"}},
            },
        },
        "recommend_neon_review": {"type": "boolean"},
        "recommend_neon_reason": {"type": "string"},
    },
}

HttpCall = Callable[[str, str, dict[str, str], bytes | None], tuple[int, str]]


def parse_bool(raw: str) -> bool:
    return raw.strip().lower() in ("1", "true", "yes", "on")


def parse_csv(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def parse_int(raw: str, default: int, *, minimum: int = 1) -> int:
    try:
        val = int(raw.strip())
        return max(minimum, val)
    except (ValueError, AttributeError):
        return default


def sanitize_output(text: str, secrets_list: list[str]) -> str:
    cleaned = text
    for secret in secrets_list:
        if secret:
            cleaned = cleaned.replace(secret, "***")
    return cleaned


def default_http_call(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None = None,
    timeout: float = 90.0,
) -> tuple[int, str]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return exc.code, err_body


def _gh_headers(token: str) -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "aivn-common-action-flows-ai-review/1.0",
        "Content-Type": "application/json",
    }


def _matches_any_glob(filename: str, globs: list[str]) -> bool:
    basename = pathlib.PurePosixPath(filename).name
    for pattern in globs:
        if fnmatch.fnmatchcase(filename, pattern) or fnmatch.fnmatchcase(basename, pattern):
            return True
    return False


def is_included_file(filename: str, include_globs: list[str]) -> bool:
    if not include_globs or "*" in include_globs:
        return True
    return _matches_any_glob(filename, include_globs)


def is_excluded_file(filename: str, exclude_globs: list[str]) -> bool:
    return _matches_any_glob(filename, exclude_globs)


def resolve_auto_model(
    *,
    requested_model: str,
    requested_tier: str,
    trigger_mode: str,
    changed_lines: int,
    small_pr_model: str = "gemini-3.5-flash-lite",
    large_pr_model: str = "gemini-4-hydrogen",
    small_pr_line_threshold: int = 150,
) -> tuple[str, str]:
    """Select flash-lite (< threshold) or Hydrogen (>= threshold) for auto PR summaries.

    Neon is never selected automatically on `pr-created`.
    """
    if trigger_mode == "pr-created" or requested_model in ("", "auto"):
        if changed_lines < small_pr_line_threshold:
            return small_pr_model, "flash-lite"
        return large_pr_model, "hydrogen"
    return requested_model, requested_tier


def build_diff_bundle(
    files: list[dict[str, Any]],
    *,
    include_globs: list[str] | None = None,
    exclude_globs: list[str],
    max_files: int,
    max_diff_chars: int,
) -> tuple[str, list[str], list[str], int, int]:
    """Build bounded PR diff text and return (diff_text, included, skipped, additions, deletions)."""
    inc_patterns = include_globs if include_globs is not None else ["*"]
    included: list[str] = []
    skipped: list[str] = []
    chunks: list[str] = []
    total_chars = 0
    total_additions = 0
    total_deletions = 0

    for item in files:
        filename = str(item.get("filename", "")).strip()
        if not filename:
            continue

        status = str(item.get("status", "modified"))
        additions = int(item.get("additions", 0) or 0)
        deletions = int(item.get("deletions", 0) or 0)

        if not is_included_file(filename, inc_patterns):
            skipped.append(f"{filename} (not in include_globs)")
            continue

        if is_excluded_file(filename, exclude_globs):
            skipped.append(f"{filename} (excluded pattern)")
            continue

        patch = item.get("patch")
        if not isinstance(patch, str) or not patch.strip():
            skipped.append(f"{filename} ({status}, binary or diff unavailable via API)")
            continue

        # Count lines across all filtered reviewable text files for threshold routing.
        total_additions += additions
        total_deletions += deletions

        if len(included) >= max_files:
            skipped.append(f"{filename} (exceeded max_files={max_files})")
            continue

        header = f"### File: `{filename}` ({status}, +{additions}/-{deletions})\n```diff\n"
        footer = "\n```\n"
        candidate = f"{header}{patch}{footer}"

        if total_chars + len(candidate) > max_diff_chars:
            remaining = max_diff_chars - total_chars - len(header) - len("\n... [diff truncated]\n```\n")
            if remaining >= 400:
                clipped = patch[:remaining].rsplit("\n", 1)[0] or patch[:remaining]
                chunks.append(f"{header}{clipped}\n... [diff truncated]{footer}")
                included.append(filename)
                total_chars = max_diff_chars
            else:
                skipped.append(f"{filename} (diff budget reached)")
            continue

        chunks.append(candidate)
        included.append(filename)
        total_chars += len(candidate)

    diff_text = "\n".join(chunks)
    if skipped:
        diff_text += "\n### Omitted / Skipped Files\n" + "\n".join(f"- {s}" for s in skipped) + "\n"
    return diff_text, included, skipped, total_additions, total_deletions


def load_text_file(path_str: str, *, max_chars: int = 8000) -> str:
    if not path_str:
        return ""
    path = pathlib.Path(path_str)
    if not path.is_file():
        return ""
    try:
        content = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if len(content) > max_chars:
        content = content[:max_chars] + "\n... [truncated]"
    return content


def load_summary_rules(summary_rules_file: str, *, max_chars: int = 8000) -> str:
    """Load `.github/ai-summary-rules.md` from workspace or fall back to built-in default."""
    override = load_text_file(summary_rules_file, max_chars=max_chars)
    if override:
        return override
    builtin = pathlib.Path(__file__).resolve().with_name("ai-summary-rules.md")
    return load_text_file(str(builtin), max_chars=max_chars)


def load_context_files(context_files: list[str], *, max_total_chars: int = 16000) -> str:
    """Safely load explicit relative workspace files outside the PR diff."""
    if not context_files:
        return ""
    root = pathlib.Path.cwd().resolve()
    parts: list[str] = []
    used = 0
    for rel in context_files:
        candidate = (root / rel).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            continue
        if not candidate.is_file():
            continue
        content = load_text_file(str(candidate), max_chars=max(500, max_total_chars - used))
        if not content:
            continue
        block = f"### Context File: `{rel}`\n```\n{content}\n```"
        if used + len(block) > max_total_chars:
            break
        parts.append(block)
        used += len(block)
    return "\n\n".join(parts)


def build_prompts(
    *,
    pr_data: dict[str, Any],
    diff_bundle: str,
    trigger_mode: str,
    model_tier: str,
    reviewer_login: str,
    reviewer_prompt: str,
    comment_context: str,
    summary_rules: str,
    repo_rules: str,
    context_bundle: str,
    custom_instructions: str,
    review_language: str,
) -> tuple[str, str]:
    """Return (system_instruction, user_prompt) tailored for summary vs Hydrogen/Neon mention."""
    tier_lower = model_tier.strip().lower()
    is_neon = tier_lower == "neon"

    if trigger_mode == "pr-created":
        role_desc = (
            "You generate a structured JSON pull request summary for engineers. "
            "Describe exact code, schema, interface, and control-flow changes rather than conversational discussion. "
            "Never output emojis or icons."
        )
    elif is_neon:
        role_desc = (
            "You are Gemini 4 Neon, the senior deep-review agent on this repository. "
            "A human reviewer explicitly requested deep verification. "
            "Focus on subtle bugs, edge cases, concurrency/state issues, security, and API regressions, "
            "and provide concrete fix snippets where relevant."
        )
    else:
        role_desc = (
            "You are Gemini 4 Hydrogen, the fast PR review assistant on this repository. "
            "Answer the reviewer's request directly based on the PR diff and context."
        )

    system_lines = [
        role_desc,
        "",
        "Grounding Rules:",
        "1. State only file paths, symbols, line hints, counts, and behaviors visible in the provided diff or context.",
        "2. Do not invent unseen files, test runs, or line numbers. Note truncated or omitted files explicitly.",
        f"3. Write all text fields in {review_language}.",
    ]

    if summary_rules:
        system_lines.extend(["", "Summary Structure & Anti-Slop Writing Rules:", summary_rules])

    if repo_rules:
        system_lines.extend(["", "Repository Review Rules:", repo_rules])

    if custom_instructions:
        system_lines.extend(["", "Additional Caller Instructions:", custom_instructions])

    pr_title = str(pr_data.get("title", "")).strip()
    pr_body = str(pr_data.get("body") or "").strip()
    if len(pr_body) > 4000:
        pr_body = pr_body[:4000] + "\n... [PR description truncated]"
    base_ref = str((pr_data.get("base") or {}).get("ref", "")).strip()
    head_ref = str((pr_data.get("head") or {}).get("ref", "")).strip()
    author = str((pr_data.get("user") or {}).get("login", "")).strip()

    user_lines = [
        f"## Pull Request #{pr_data.get('number', '')}: {pr_title}",
        f"- **Author:** @{author}",
        f"- **Branches:** `{head_ref}` -> `{base_ref}`",
        f"- **Trigger Mode:** `{trigger_mode}`",
    ]
    if reviewer_login and trigger_mode != "pr-created":
        user_lines.append(f"- **Requested by:** @{reviewer_login}")
    if pr_body:
        user_lines.extend(["", "### PR Description", pr_body])
    if comment_context:
        user_lines.extend(["", "### Inline Comment Context", comment_context])
    if reviewer_prompt:
        user_lines.extend(["", "### Reviewer Request / Question", reviewer_prompt])
    if context_bundle:
        user_lines.extend(["", context_bundle])
    user_lines.extend(["", "### Changed Files Diff", diff_bundle or "_No reviewable text diff available._"])

    return "\n".join(system_lines), "\n".join(user_lines)


def extract_gemini_text(response_json: dict[str, Any]) -> str:
    candidates = response_json.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        block_reason = (response_json.get("promptFeedback") or {}).get("blockReason", "")
        if block_reason:
            raise SystemExit(f"ERROR: Gemini response blocked (blockReason={block_reason}).")
        raise SystemExit("ERROR: Gemini API returned no candidates.")

    first = candidates[0] if isinstance(candidates[0], dict) else {}
    parts = ((first.get("content") or {}).get("parts")) or []
    texts: list[str] = []
    for part in parts:
        if isinstance(part, dict) and not part.get("thought") and isinstance(part.get("text"), str):
            texts.append(part["text"])

    combined = "\n".join(texts).strip()
    if not combined:
        finish_reason = first.get("finishReason", "unknown")
        raise SystemExit(f"ERROR: Gemini API returned empty text (finishReason={finish_reason}).")
    return combined


def call_gemini_api(
    *,
    api_base_url: str,
    model: str,
    api_key: str,
    system_instruction: str,
    user_prompt: str,
    thinking_level: str,
    response_schema: dict[str, Any] | None,
    http_call: HttpCall,
    secrets_to_redact: list[str],
    max_attempts: int = 3,
) -> str:
    url = f"{api_base_url.rstrip('/')}/models/{urllib.parse.quote(model, safe='')}:generateContent"

    generation_config: dict[str, Any] = {
        "temperature": 0.2,
        "maxOutputTokens": 8192,
    }
    if model.strip().lower().startswith("gemini-4"):
        level = thinking_level.strip().upper()
        generation_config["thinkingConfig"] = {
            "thinkingLevel": level if level in VALID_THINKING_LEVELS else "HIGH"
        }
    if response_schema is not None:
        generation_config["responseMimeType"] = "application/json"
        generation_config["responseJsonSchema"] = response_schema

    payload = {
        "systemInstruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": generation_config,
    }
    encoded = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }

    last_status = 0
    last_body = ""
    for attempt in range(1, max_attempts + 1):
        status, body = http_call("POST", url, headers, encoded)
        if status == 200:
            try:
                parsed = json.loads(body)
            except json.JSONDecodeError as exc:
                raise SystemExit(f"ERROR: Invalid JSON from Gemini API: {exc}") from exc
            return extract_gemini_text(parsed)

        last_status = status
        last_body = sanitize_output(body, secrets_to_redact)
        if status in (429, 500, 502, 503, 504) and attempt < max_attempts:
            time.sleep(min(2 * attempt, 6))
            continue
        break

    raise SystemExit(
        f"ERROR: Gemini API call failed for model `{model}` (HTTP {last_status}): {last_body[:1000]}"
    )


def render_pr_summary_markdown(
    *,
    raw_output: str,
    included_count: int,
    skipped_count: int,
    total_additions: int,
    total_deletions: int,
) -> str:
    """Render structured PR summary JSON into GitHub-flavored Markdown."""
    scope_line = f"{included_count} file(s) reviewed (+{total_additions} / -{total_deletions})"
    if skipped_count:
        scope_line += f", {skipped_count} omitted"

    cleaned = raw_output.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").lstrip("json").strip()

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        data = None

    if not isinstance(data, dict):
        return "\n".join(
            [
                AUTO_SUMMARY_MARKER,
                "## AI Pull Request Summary",
                f"**Scope** {scope_line}",
                "",
                raw_output.strip(),
            ]
        ) + "\n"

    pr_type = str(data.get("pr_type", "other")).strip() or "other"
    risk_raw = str(data.get("risk_level", "low")).strip().lower()
    risk_label = risk_raw if risk_raw in ("low", "medium", "high") else "medium"
    risk_reason = str(data.get("risk_reason", "")).strip()
    tldr = str(data.get("tldr", "")).strip()

    lines = [
        AUTO_SUMMARY_MARKER,
        "## AI Pull Request Summary",
        f"**Type** `{pr_type}` | **Risk** `{risk_label}` | **Scope** {scope_line}",
        "",
        "### Summary",
        tldr + (f" Risk rationale, {risk_reason}" if risk_reason else ""),
        "",
        "### Changes",
    ]

    key_changes = data.get("key_changes") or []
    if isinstance(key_changes, list) and key_changes:
        for item in key_changes:
            if not isinstance(item, dict):
                continue
            area = str(item.get("area", "General")).strip()
            summary = str(item.get("summary", "")).strip()
            files = [f"`{f}`" for f in (item.get("files") or []) if isinstance(f, str) and f.strip()]
            files_suffix = f" ({', '.join(files)})" if files else ""
            lines.append(f"- **{area}**{files_suffix}, {summary}")
    else:
        lines.append("- No grouped changes reported.")

    lines.extend(["", "### Review Focus"])
    focus_items = data.get("review_focus") or []
    sev_labels = {"critical": "[CRITICAL]", "attention": "[ATTENTION]", "note": "[NOTE]"}
    if isinstance(focus_items, list) and focus_items:
        for item in focus_items:
            if not isinstance(item, dict):
                continue
            sev = sev_labels.get(str(item.get("severity", "note")).lower(), "[NOTE]")
            fpath = str(item.get("file", "general")).strip()
            lhint = str(item.get("line_hint", "")).strip()
            loc = f"`{fpath}:{lhint}`" if lhint else f"`{fpath}`"
            point = str(item.get("point", "")).strip()
            lines.append(f"- **{sev}** {loc} {point}")
    else:
        lines.append("No hotspots flagged in the diff.")

    walkthrough = data.get("file_walkthrough") or []
    if isinstance(walkthrough, list) and walkthrough:
        lines.extend(
            [
                "",
                "<details>",
                f"<summary>File Diff Manifest ({len(walkthrough)} file(s))</summary>",
                "",
                "| File | Change | Delta |",
                "| :--- | :---: | :--- |",
            ]
        )
        for wf in walkthrough:
            if not isinstance(wf, dict):
                continue
            p = str(wf.get("path", "")).strip().replace("|", "\\|")
            ct = str(wf.get("change_type", "modified")).strip()
            sm = str(wf.get("summary", "")).strip().replace("|", "\\|")
            lines.append(f"| `{p}` | `{ct}` | {sm} |")
        lines.extend(["", "</details>"])

    checks = data.get("checks_and_gaps") or {}
    tests_ok = bool(checks.get("tests_included", False))
    docs_ok = bool(checks.get("docs_updated", False))
    breaking = bool(checks.get("breaking_change", False))
    missing = [str(m).strip() for m in (checks.get("missing_items") or []) if str(m).strip()]

    lines.extend(
        [
            "",
            "### Verification & Gaps",
            (
                f"- **Tests** `{'yes' if tests_ok else 'no'}` | "
                f"**Docs** `{'yes' if docs_ok else 'no'}` | "
                f"**Breaking Change** `{'yes' if breaking else 'no'}`"
            ),
            f"- **Gaps** {', '.join(missing) if missing else 'none'}",
        ]
    )

    if bool(data.get("recommend_neon_review", False)):
        neon_reason = str(data.get("recommend_neon_reason", "")).strip() or "Complex logic or risk detected."
        lines.extend(
            [
                "",
                f"> **Deep Review Suggested (Neon)** {neon_reason} Comment `@neon` or `/deep-review` to run Gemini 4 Neon.",
            ]
        )

    return "\n".join(lines) + "\n"


def format_mention_comment(
    *,
    review_markdown: str,
    trigger_mode: str,
    model: str,
    model_tier: str,
    thinking_level: str,
    head_sha: str,
    reviewer_login: str,
    included_count: int,
    skipped_count: int,
) -> str:
    tier_lower = model_tier.strip().lower()
    is_neon = tier_lower == "neon"
    marker = f"{MENTION_MARKER_PREFIX}{tier_lower} -->"
    if is_neon:
        badge = "🧠 Gemini 4 Neon (Deep Review)"
    elif tier_lower == "flash-lite":
        badge = "⚡ Gemini 3.5 Flash-Lite (Quick Review)"
    else:
        badge = "⚡ Gemini 4 Hydrogen (Fast Review)"
    short_sha = head_sha[:8] if head_sha else "unknown"

    if trigger_mode == "manual":
        trigger_line = f"**Trigger:** Manual run by @{reviewer_login or 'maintainer'} · **Commit:** `{short_sha}`"
    else:
        trigger_line = f"**Trigger:** Requested by @{reviewer_login or 'reviewer'} · **Commit:** `{short_sha}`"

    scope_line = f"**Scope:** {included_count} file(s) reviewed"
    if skipped_count:
        scope_line += f", {skipped_count} omitted"

    thinking_note = f" (`thinking={thinking_level}`)" if model.strip().lower().startswith("gemini-4") else ""
    lines = [
        marker,
        f"## {badge}",
        f"{trigger_line} · **Model:** `{model}`{thinking_note} · {scope_line}",
        "",
        review_markdown.strip(),
    ]
    return "\n".join(lines) + "\n"


def fetch_pr_files(
    *,
    api_url: str,
    repository: str,
    pr_number: str,
    github_token: str,
    http_call: HttpCall,
    secrets_to_redact: list[str],
    max_pages: int = 5,
) -> list[dict[str, Any]]:
    all_files: list[dict[str, Any]] = []
    headers = _gh_headers(github_token)
    for page in range(1, max_pages + 1):
        url = f"{api_url.rstrip('/')}/repos/{repository}/pulls/{pr_number}/files?per_page=100&page={page}"
        status, body = http_call("GET", url, headers, None)
        if status != 200:
            raise SystemExit(
                f"ERROR: Failed to fetch PR #{pr_number} files (HTTP {status}): "
                f"{sanitize_output(body, secrets_to_redact)[:500]}"
            )
        batch = json.loads(body)
        if not isinstance(batch, list) or not batch:
            break
        all_files.extend(item for item in batch if isinstance(item, dict))
        if len(batch) < 100:
            break
    return all_files


def post_or_update_pr_comment(
    *,
    api_url: str,
    repository: str,
    pr_number: str,
    github_token: str,
    comment_body: str,
    trigger_mode: str,
    http_call: HttpCall,
    secrets_to_redact: list[str],
) -> str:
    headers = _gh_headers(github_token)
    base_comments_url = f"{api_url.rstrip('/')}/repos/{repository}/issues/{pr_number}/comments"

    existing_comment_id: int | None = None
    if trigger_mode == "pr-created":
        status, body = http_call("GET", f"{base_comments_url}?per_page=100", headers, None)
        if status == 200:
            try:
                comments = json.loads(body)
                if isinstance(comments, list):
                    for c in comments:
                        if not isinstance(c, dict):
                            continue
                        c_body = str(c.get("body", ""))
                        if AUTO_SUMMARY_MARKER in c_body or LEGACY_AUTO_HYDROGEN_MARKER in c_body:
                            existing_comment_id = int(c["id"])
                            break
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                existing_comment_id = None

    payload = json.dumps({"body": comment_body}).encode("utf-8")
    if existing_comment_id is not None:
        patch_url = f"{api_url.rstrip('/')}/repos/{repository}/issues/comments/{existing_comment_id}"
        status, resp_body = http_call("PATCH", patch_url, headers, payload)
    else:
        status, resp_body = http_call("POST", base_comments_url, headers, payload)

    if status not in (200, 201):
        raise SystemExit(
            f"ERROR: Failed to post PR comment on #{pr_number} (HTTP {status}): "
            f"{sanitize_output(resp_body, secrets_to_redact)[:500]}"
        )
    try:
        return str(json.loads(resp_body).get("html_url", ""))
    except json.JSONDecodeError:
        return ""


def add_eyes_reaction(
    *,
    api_url: str,
    repository: str,
    comment_id: str,
    comment_kind: str,
    github_token: str,
    http_call: HttpCall,
) -> None:
    if not comment_id or comment_kind not in ("issue_comment", "review_comment"):
        return
    endpoint = (
        f"{api_url.rstrip('/')}/repos/{repository}/issues/comments/{comment_id}/reactions"
        if comment_kind == "issue_comment"
        else f"{api_url.rstrip('/')}/repos/{repository}/pulls/comments/{comment_id}/reactions"
    )
    payload = json.dumps({"content": "eyes"}).encode("utf-8")
    try:
        http_call("POST", endpoint, _gh_headers(github_token), payload)
    except Exception:
        pass


def run_gemini_review(
    *,
    repository: str,
    pr_number: str,
    trigger_mode: str,
    model: str,
    model_tier: str,
    small_pr_model: str = "gemini-3.5-flash-lite",
    large_pr_model: str = "gemini-4-hydrogen",
    small_pr_line_threshold: int = 150,
    thinking_level: str,
    reviewer_login: str,
    reviewer_prompt: str,
    comment_id: str,
    comment_kind: str,
    comment_context: str,
    allow_fork_prs: bool,
    max_diff_chars: int,
    max_files: int,
    include_globs: list[str] | None = None,
    exclude_globs: list[str],
    context_files: list[str] | None = None,
    summary_rules_file: str = ".github/ai-summary-rules.md",
    repo_rules_file: str,
    custom_instructions: str,
    review_language: str,
    github_token: str,
    gemini_api_key: str,
    api_url: str = "https://api.github.com",
    gemini_api_base_url: str = "https://generativelanguage.googleapis.com/v1beta",
    dry_run: bool = False,
    http_call: HttpCall | None = None,
) -> tuple[int, bool, str, str, int]:
    """Execute PR AI summary/review. Returns (exit_code, reviewed, comment_url, model_used, changed_lines)."""
    sender = http_call or default_http_call
    secrets_list = [github_token, gemini_api_key]

    if not github_token:
        raise SystemExit("ERROR: Missing GITHUB_TOKEN.")

    pr_url = f"{api_url.rstrip('/')}/repos/{repository}/pulls/{pr_number}"
    status, pr_body_raw = sender("GET", pr_url, _gh_headers(github_token), None)
    if status != 200:
        raise SystemExit(
            f"ERROR: Failed to fetch PR #{pr_number} metadata (HTTP {status}): "
            f"{sanitize_output(pr_body_raw, secrets_list)[:500]}"
        )
    pr_data = json.loads(pr_body_raw)

    if str(pr_data.get("state", "open")).lower() != "open":
        write_summary(pr_number=pr_number, model=model, status="Skipped", detail="PR is no longer open.")
        return 0, False, "", model, 0

    head_repo = str(((pr_data.get("head") or {}).get("repo") or {}).get("full_name", "")).strip()
    if not allow_fork_prs and (not head_repo or head_repo.lower() != repository.lower()):
        write_summary(
            pr_number=pr_number,
            model=model,
            status="Skipped (Fork PR Guard)",
            detail=f"PR #{pr_number} head repo `{head_repo or 'unknown'}` differs from `{repository}`.",
        )
        return 0, False, "", model, 0

    if not dry_run:
        add_eyes_reaction(
            api_url=api_url,
            repository=repository,
            comment_id=comment_id,
            comment_kind=comment_kind,
            github_token=github_token,
            http_call=sender,
        )

    files = fetch_pr_files(
        api_url=api_url,
        repository=repository,
        pr_number=pr_number,
        github_token=github_token,
        http_call=sender,
        secrets_to_redact=secrets_list,
    )
    diff_bundle, included_files, skipped_files, total_additions, total_deletions = build_diff_bundle(
        files,
        include_globs=include_globs,
        exclude_globs=exclude_globs,
        max_files=max_files,
        max_diff_chars=max_diff_chars,
    )
    changed_lines = total_additions + total_deletions

    selected_model, selected_tier = resolve_auto_model(
        requested_model=model,
        requested_tier=model_tier,
        trigger_mode=trigger_mode,
        changed_lines=changed_lines,
        small_pr_model=small_pr_model,
        large_pr_model=large_pr_model,
        small_pr_line_threshold=small_pr_line_threshold,
    )

    summary_rules = load_summary_rules(summary_rules_file)
    repo_rules = load_text_file(repo_rules_file)
    context_bundle = load_context_files(context_files or [])
    system_instruction, user_prompt = build_prompts(
        pr_data=pr_data,
        diff_bundle=diff_bundle,
        trigger_mode=trigger_mode,
        model_tier=selected_tier,
        reviewer_login=reviewer_login,
        reviewer_prompt=reviewer_prompt,
        comment_context=comment_context,
        summary_rules=summary_rules,
        repo_rules=repo_rules,
        context_bundle=context_bundle,
        custom_instructions=custom_instructions,
        review_language=review_language,
    )

    if dry_run:
        write_summary(
            pr_number=pr_number,
            model=selected_model,
            status="Dry run (API call and PR comment skipped)",
            detail=(
                f"Prepared prompt ({len(user_prompt)} chars) for {len(included_files)} file(s), "
                f"{changed_lines} reviewable lines."
            ),
        )
        return 0, False, "", selected_model, changed_lines

    if not gemini_api_key:
        raise SystemExit("ERROR: Missing GEMINI_API_KEY secret.")

    response_schema = PR_SUMMARY_SCHEMA if trigger_mode == "pr-created" else None
    raw_output = call_gemini_api(
        api_base_url=gemini_api_base_url,
        model=selected_model,
        api_key=gemini_api_key,
        system_instruction=system_instruction,
        user_prompt=user_prompt,
        thinking_level=thinking_level,
        response_schema=response_schema,
        http_call=sender,
        secrets_to_redact=secrets_list,
    )

    head_sha = str((pr_data.get("head") or {}).get("sha", "")).strip()
    if trigger_mode == "pr-created":
        formatted_comment = render_pr_summary_markdown(
            raw_output=raw_output,
            included_count=len(included_files),
            skipped_count=len(skipped_files),
            total_additions=total_additions,
            total_deletions=total_deletions,
        )
    else:
        formatted_comment = format_mention_comment(
            review_markdown=raw_output,
            trigger_mode=trigger_mode,
            model=selected_model,
            model_tier=selected_tier,
            thinking_level=thinking_level,
            head_sha=head_sha,
            reviewer_login=reviewer_login,
            included_count=len(included_files),
            skipped_count=len(skipped_files),
        )

    comment_url = post_or_update_pr_comment(
        api_url=api_url,
        repository=repository,
        pr_number=pr_number,
        github_token=github_token,
        comment_body=formatted_comment,
        trigger_mode=trigger_mode,
        http_call=sender,
        secrets_to_redact=secrets_list,
    )
    write_summary(
        pr_number=pr_number,
        model=selected_model,
        status="Posted",
        detail=f"Reviewed {len(included_files)} file(s) ({changed_lines} lines). Comment: {comment_url or '(posted)'}",
    )
    return 0, True, comment_url, selected_model, changed_lines


def write_github_output(outputs: dict[str, str]) -> None:
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if not gh_out:
        return
    with open(gh_out, "a", encoding="utf-8") as fh:
        for key, value in outputs.items():
            clean = value.replace("\r", " ").replace("\n", " ")
            fh.write(f"{key}={clean}\n")


def write_summary(*, pr_number: str, model: str, status: str, detail: str) -> None:
    lines = [
        "## Gemini AI PR Review",
        "",
        f"- **Pull Request:** `#{pr_number}`",
        f"- **Model:** `{model}`",
        f"- **Status:** {status}",
        f"- **Details:** {detail}",
    ]
    text = "\n".join(lines) + "\n"
    print(text)

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(text)


def main() -> int:
    rc, reviewed, comment_url, model_used, changed_lines = run_gemini_review(
        repository=os.environ.get("INPUT_REPOSITORY", "").strip(),
        pr_number=os.environ.get("INPUT_PR_NUMBER", "").strip(),
        trigger_mode=os.environ.get("INPUT_TRIGGER_MODE", "").strip(),
        model=os.environ.get("INPUT_MODEL", "").strip(),
        model_tier=os.environ.get("INPUT_MODEL_TIER", "auto").strip(),
        small_pr_model=os.environ.get("INPUT_SMALL_PR_MODEL", "gemini-3.5-flash-lite").strip()
        or "gemini-3.5-flash-lite",
        large_pr_model=os.environ.get("INPUT_LARGE_PR_MODEL", "gemini-4-hydrogen").strip() or "gemini-4-hydrogen",
        small_pr_line_threshold=parse_int(os.environ.get("INPUT_SMALL_PR_LINE_THRESHOLD", "150"), 150, minimum=1),
        thinking_level=os.environ.get("INPUT_THINKING_LEVEL", "HIGH").strip(),
        reviewer_login=os.environ.get("INPUT_REVIEWER_LOGIN", "").strip(),
        reviewer_prompt=os.environ.get("INPUT_REVIEWER_PROMPT", "").strip(),
        comment_id=os.environ.get("INPUT_COMMENT_ID", "").strip(),
        comment_kind=os.environ.get("INPUT_COMMENT_KIND", "none").strip(),
        comment_context=os.environ.get("INPUT_COMMENT_CONTEXT", "").strip(),
        allow_fork_prs=parse_bool(os.environ.get("INPUT_ALLOW_FORK_PRS", "false")),
        max_diff_chars=parse_int(os.environ.get("INPUT_MAX_DIFF_CHARS", "120000"), 120000, minimum=1000),
        max_files=parse_int(os.environ.get("INPUT_MAX_FILES", "60"), 60, minimum=1),
        include_globs=parse_csv(os.environ.get("INPUT_INCLUDE_GLOBS", "*")),
        exclude_globs=parse_csv(os.environ.get("INPUT_EXCLUDE_GLOBS", DEFAULT_EXCLUDE_GLOBS)),
        context_files=parse_csv(os.environ.get("INPUT_CONTEXT_FILES", "")),
        summary_rules_file=os.environ.get("INPUT_SUMMARY_RULES_FILE", ".github/ai-summary-rules.md").strip(),
        repo_rules_file=os.environ.get("INPUT_REPO_RULES_FILE", ".github/ai-review-rules.md").strip(),
        custom_instructions=os.environ.get("INPUT_CUSTOM_INSTRUCTIONS", "").strip(),
        review_language=os.environ.get("INPUT_REVIEW_LANGUAGE", "English").strip() or "English",
        github_token=os.environ.get("GITHUB_TOKEN", "").strip(),
        gemini_api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
        api_url=os.environ.get("INPUT_API_URL", os.environ.get("GITHUB_API_URL", "https://api.github.com")).strip(),
        gemini_api_base_url=os.environ.get(
            "INPUT_GEMINI_API_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
        ).strip(),
        dry_run=parse_bool(os.environ.get("INPUT_DRY_RUN", "false")),
    )
    write_github_output(
        {
            "reviewed": "true" if reviewed else "false",
            "comment_url": comment_url,
            "model_used": model_used,
            "changed_lines": str(changed_lines),
        }
    )
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
