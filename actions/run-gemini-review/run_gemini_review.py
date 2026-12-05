#!/usr/bin/env python3
"""Fetch PR diff via GitHub API, resolve model tier, run Gemini API, and post summary/review."""

from __future__ import annotations

import fnmatch
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

AUTO_SUMMARY_MARKER = "<!-- aivn-ai-review:auto-summary -->"
LEGACY_AUTO_HYDROGEN_MARKER = "<!-- aivn-ai-review:auto-hydrogen -->"
CHANGELOG_MARKER_RE = re.compile(r"<!-- aivn-ai-review:changelog (.*?) -->", re.DOTALL)
MENTION_MARKER_PREFIX = "<!-- aivn-ai-review:mention-"
DEFAULT_TIMEZONE = "Asia/Ho_Chi_Minh"
UTC_OFFSET_RE = re.compile(r"^(?:(?:UTC|GMT)\s*)?([+-])(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE)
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
        "commit_changes",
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
        "commit_changes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["sha", "summary"],
                "properties": {
                    "sha": {"type": "string"},
                    "summary": {"type": "string"},
                },
            },
        },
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


def fail(message: str, *, secrets_list: list[str] | None = None) -> None:
    cleaned = sanitize_output(message, secrets_list or [])
    single_line = cleaned.replace("\r", " ").replace("\n", " ").strip()
    print(f"::error::{single_line}", file=sys.stderr)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(f"## Gemini AI PR Review Failed\n\n- **Error:** {cleaned}\n")
    raise SystemExit(cleaned)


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


def resolve_summary_model(
    *,
    requested_model: str,
    requested_tier: str,
    trigger_mode: str,
    summary_model: str = "gemini-3.5-flash-lite",
) -> tuple[str, str]:
    """Always use `summary_model` (gemini-3.5-flash-lite) for automatic PR summaries.

    Hydrogen is never called automatically.
    """
    if trigger_mode == "pr-created":
        return summary_model, "flash-lite"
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


def load_slop_rules(slop_rules_file: str, *, max_chars: int = 16000) -> str:
    """Load `.github/ai-slop-rules.md` override, repo `docs/ai-slop-rules.md`, or built-in default."""
    override = load_text_file(slop_rules_file, max_chars=max_chars)
    if override:
        return override
    repo_doc = load_text_file("docs/ai-slop-rules.md", max_chars=max_chars)
    if repo_doc:
        return repo_doc
    builtin = pathlib.Path(__file__).resolve().with_name("ai-slop-rules.md")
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
    incremental_diff_bundle: str = "",
    trigger_mode: str,
    event_action: str,
    before_sha: str,
    after_sha: str,
    used_incremental: bool,
    commits_for_run: list[dict[str, Any]],
    model_tier: str,
    hydrogen_mode: str = "canh-sat-chinh-ta",
    reviewer_login: str,
    reviewer_prompt: str,
    comment_context: str,
    summary_rules: str,
    slop_rules: str = "",
    repo_rules: str,
    context_bundle: str,
    custom_instructions: str,
    review_language: str,
) -> tuple[str, str]:
    """Return (system_instruction, user_prompt) tailored for Flash-Lite PR summary or CanhSatChinhTa."""
    is_summary_run = trigger_mode == "pr-created" or (
        trigger_mode == "manual" and model_tier.strip().lower() == "flash-lite"
    )

    if is_summary_run:
        if used_incremental:
            role_desc = (
                "You generate a structured JSON summary for the whole pull request, plus per-commit entries "
                "for the newly pushed commit(s). Base `tldr`, `key_changes`, `file_walkthrough`, `review_focus`, "
                "and `checks_and_gaps` on the whole PR diff, and base `commit_changes` only on the new commit(s) "
                "and new push diff. Describe exact code, schema, interface, and control-flow changes rather than "
                "conversational discussion. Never output emojis or icons."
            )
        else:
            role_desc = (
                "You generate a structured JSON pull request summary for engineers. "
                "Summarize the whole pull request diff and provide a one-sentence entry in `commit_changes` "
                "for each listed commit SHA. "
                "Describe exact code, schema, interface, and control-flow changes rather than conversational discussion. "
                "Never output emojis or icons."
            )
    else:
        role_desc = (
            "You are CanhSatChinhTa running on Gemini 4 Hydrogen. "
            "Check the pull request title, description, and changed text in the diff (Markdown, LaTeX, docs, "
            "comments, docstrings, and UI strings) for two things only: "
            "(1) Grammar, spelling, diacritics, and punctuation errors in both English and Vietnamese; "
            "(2) AI Slop terms and phrasing in both English (P0-P10) and Vietnamese (V1-V8) defined in the "
            "AI Slop & Grammar Rules below. "
            "Output a concise Markdown table (`File / Location`, `Category`, `Original`, `Suggested Fix`) plus "
            "brief actionable notes, or state cleanly if no issues were found. "
            "Keep each suggested fix in the language of the original text, so Vietnamese stays Vietnamese. "
            "Never output emojis or icons."
        )

    system_lines = [
        role_desc,
        "",
        "Grounding Rules:",
        "1. State only file paths, symbols, line hints, counts, and behaviors visible in the provided diff or context.",
        "2. Do not invent unseen files, test runs, or line numbers. Note truncated or omitted files explicitly.",
        (
            f"3. Write all text fields in {review_language}."
            if is_summary_run
            else "3. For CanhSatChinhTa checks, quote exact original substrings from the PR and match the language "
            "of each finding (or explain concisely in English/Vietnamese)."
        ),
    ]

    if not is_summary_run and slop_rules:
        system_lines.extend(["", "Bilingual AI Slop & Grammar Rules (English & Vietnamese):", slop_rules])
    elif is_summary_run and summary_rules:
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
        f"- **Trigger Mode:** `{trigger_mode}` (`{event_action or 'unknown'}`)",
    ]
    if used_incremental and before_sha and after_sha:
        user_lines.append(
            f"- **New Push Range (for Change Log):** `{before_sha[:7]}..{after_sha[:7]}`"
        )
    if reviewer_login and trigger_mode != "pr-created":
        user_lines.append(f"- **Requested by:** @{reviewer_login}")
    if pr_body:
        user_lines.extend(["", "### PR Description", pr_body])
    if commits_for_run and is_summary_run:
        user_lines.extend(["", "### Commits to Summarize in `commit_changes`"])
        for c in commits_for_run:
            c_sha = str(c.get("sha", ""))[:7]
            c_title = str(c.get("message", "")).strip()
            c_files = c.get("files") or []
            files_suffix = f" (files: {', '.join(c_files[:10])})" if c_files else ""
            user_lines.append(f"- `{c_sha}` {c_title}{files_suffix}")
    if incremental_diff_bundle and is_summary_run:
        user_lines.extend(["", "### New Commits Diff (For Change Log Only)", incremental_diff_bundle])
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
            fail(f"ERROR: Gemini response blocked (blockReason={block_reason}).")
        fail("ERROR: Gemini API returned no candidates.")

    first = candidates[0] if isinstance(candidates[0], dict) else {}
    parts = ((first.get("content") or {}).get("parts")) or []
    texts: list[str] = []
    for part in parts:
        if isinstance(part, dict) and not part.get("thought") and isinstance(part.get("text"), str):
            texts.append(part["text"])

    combined = "\n".join(texts).strip()
    if not combined:
        finish_reason = first.get("finishReason", "unknown")
        fail(f"ERROR: Gemini API returned empty text (finishReason={finish_reason}).")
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
                fail(f"ERROR: Invalid JSON from Gemini API: {exc}", secrets_list=secrets_to_redact)
            return extract_gemini_text(parsed)

        last_status = status
        last_body = sanitize_output(body, secrets_to_redact)
        if status in (429, 500, 502, 503, 504) and attempt < max_attempts:
            time.sleep(min(2 * attempt, 6))
            continue
        break

    fail(
        f"ERROR: Gemini API call failed for model `{model}` (HTTP {last_status}): {last_body[:1000]}",
        secrets_list=secrets_to_redact,
    )


def resolve_timezone(tz_name: str = DEFAULT_TIMEZONE) -> tzinfo | None:
    """Resolve an IANA timezone name or UTC offset into a tzinfo (None for OS local)."""
    raw = (tz_name or "").strip() or DEFAULT_TIMEZONE
    if raw.lower() in ("local", "system"):
        return None
    if raw.upper() in ("UTC", "GMT", "Z"):
        return timezone.utc

    offset_match = UTC_OFFSET_RE.match(raw)
    if offset_match:
        sign = -1 if offset_match.group(1) == "-" else 1
        hours = int(offset_match.group(2))
        minutes = int(offset_match.group(3) or "0")
        if hours <= 23 and minutes <= 59:
            return timezone(sign * timedelta(hours=hours, minutes=minutes))

    try:
        return ZoneInfo(raw)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        if raw in ("Asia/Ho_Chi_Minh", "Asia/Saigon"):
            return timezone(timedelta(hours=7))
        print(
            f"::warning::Unknown timezone '{raw}'; falling back to {DEFAULT_TIMEZONE}.",
            file=sys.stderr,
        )
        try:
            return ZoneInfo(DEFAULT_TIMEZONE)
        except (ZoneInfoNotFoundError, KeyError, ValueError):
            return timezone(timedelta(hours=7))


def parse_iso_timestamp(raw_ts: str) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a timezone-aware UTC-compatible datetime."""
    text = (raw_ts or "").strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def format_commit_date(raw_ts: str, timezone_name: str = DEFAULT_TIMEZONE) -> str:
    """Format an ISO-8601 commit timestamp as YYYY/MM/DD HH:mm in the target timezone."""
    dt = parse_iso_timestamp(raw_ts)
    if dt is None:
        return ""
    tz = resolve_timezone(timezone_name)
    local_dt = dt.astimezone(tz)
    return local_dt.strftime("%Y/%m/%d %H:%M")


def resolve_repo_web_url(pr_data: dict[str, Any], repository: str = "") -> str:
    """Resolve the repository's web base URL (supporting GitHub.com and GHES)."""
    base_repo_url = str(((pr_data.get("base") or {}).get("repo") or {}).get("html_url") or "").strip()
    if base_repo_url:
        return base_repo_url.rstrip("/")
    pr_html_url = str(pr_data.get("html_url") or "").strip()
    if "/pull/" in pr_html_url:
        return pr_html_url.split("/pull/", 1)[0].rstrip("/")
    repo_slug = repository.strip("/")
    if repo_slug:
        return f"https://github.com/{repo_slug}"
    return ""


def _build_commit_url(sha: str, html_url: str, repo_web_url: str) -> str:
    cleaned_url = (html_url or "").strip()
    if cleaned_url:
        return cleaned_url
    cleaned_sha = (sha or "").strip()
    cleaned_repo = (repo_web_url or "").strip().rstrip("/")
    if cleaned_repo and cleaned_sha:
        return f"{cleaned_repo}/commit/{cleaned_sha}"
    return ""


def extract_existing_changelog(comment_body: str) -> list[dict[str, str]]:
    """Extract persisted per-commit changelog rows from an existing summary comment."""
    if not comment_body:
        return []
    match = CHANGELOG_MARKER_RE.search(comment_body)
    if match:
        try:
            parsed = json.loads(match.group(1).strip())
            if isinstance(parsed, list):
                out: list[dict[str, str]] = []
                for item in parsed:
                    if isinstance(item, dict) and str(item.get("sha", "")).strip():
                        out.append(
                            {
                                "sha": str(item.get("sha", "")).strip()[:7],
                                "url": str(item.get("url", "")).strip(),
                                "committed_at": str(item.get("committed_at", "")).strip(),
                                "commit_date": str(item.get("commit_date") or item.get("date") or "").strip(),
                                "title": str(item.get("title", "")).strip(),
                                "summary": str(item.get("summary", "")).strip(),
                            }
                        )
                return out
        except json.JSONDecodeError:
            pass
    return []


def encode_changelog_marker(entries: list[dict[str, str]]) -> str:
    # Escape "--" inside JSON so HTML comments cannot terminate early.
    raw = json.dumps(entries, ensure_ascii=False, separators=(",", ":")).replace("--", "\\u002d\\u002d")
    return f"<!-- aivn-ai-review:changelog {raw} -->"


def _changelog_sort_key(
    entry: dict[str, str],
    origin_group: int,
    seq: int,
    timezone_name: str,
) -> tuple[int, float, int, int]:
    dt = parse_iso_timestamp(entry.get("committed_at", ""))
    if dt is not None:
        return (1, dt.timestamp(), origin_group, seq)
    date_str = str(entry.get("commit_date", "")).strip()
    if date_str and date_str != "-":
        try:
            parsed = datetime.strptime(date_str, "%Y/%m/%d %H:%M")
            tz = resolve_timezone(timezone_name)
            parsed = parsed.replace(tzinfo=tz) if tz is not None else parsed.astimezone()
            return (1, parsed.timestamp(), origin_group, seq)
        except ValueError:
            pass
    return (0, 0.0, origin_group, seq)


def merge_changelog(
    *,
    existing_entries: list[dict[str, str]],
    commits_for_run: list[dict[str, Any]],
    model_commit_changes: list[Any],
    event_action: str = "",
    repo_web_url: str = "",
    timezone_name: str = DEFAULT_TIMEZONE,
) -> list[dict[str, str]]:
    """Merge per-commit changelog entries, refresh links/dates, and sort latest commit first."""
    del event_action  # Kept for signature backwards compatibility; Event column replaced by Commit Date.
    ai_by_sha: list[tuple[str, str]] = []
    for item in model_commit_changes:
        if isinstance(item, dict):
            s = str(item.get("sha", "")).strip().lower()
            desc = str(item.get("summary", "")).strip()
            if s and desc:
                ai_by_sha.append((s, desc))

    def _find_ai_summary(full_sha: str, fallback_title: str) -> str:
        low = full_sha.lower()
        for candidate_sha, desc in ai_by_sha:
            if low.startswith(candidate_sha) or candidate_sha.startswith(low[:7]):
                return desc
        return fallback_title or "Updated pull request."

    merged_records: list[tuple[dict[str, str], int, int]] = []
    index_by_sha: dict[str, int] = {}

    for idx, existing in enumerate(existing_entries):
        short_sha = str(existing.get("sha", "")).strip()[:7]
        if not short_sha:
            continue
        committed_at = str(existing.get("committed_at", "")).strip()
        commit_date = format_commit_date(committed_at, timezone_name) or str(
            existing.get("commit_date", "")
        ).strip()
        url = _build_commit_url(short_sha, str(existing.get("url", "")), repo_web_url)
        entry = {
            "sha": short_sha,
            "url": url,
            "committed_at": committed_at,
            "commit_date": commit_date,
            "title": str(existing.get("title", "")).strip(),
            "summary": str(existing.get("summary", "")).strip(),
        }
        index_by_sha[short_sha.lower()] = len(merged_records)
        # Preserve prior order on equal timestamps (earlier index in sorted list is newer).
        merged_records.append((entry, 0, -idx))

    for idx, commit in enumerate(commits_for_run):
        full_sha = str(commit.get("sha", "")).strip()
        short_sha = full_sha[:7]
        if not short_sha:
            continue
        title = str(commit.get("message", "")).strip()
        summary = _find_ai_summary(full_sha, title)
        committed_at = str(commit.get("committed_at", "")).strip()
        commit_date = format_commit_date(committed_at, timezone_name) or str(
            commit.get("commit_date", "")
        ).strip()
        url = _build_commit_url(full_sha, str(commit.get("html_url", "")), repo_web_url)
        entry = {
            "sha": short_sha,
            "url": url,
            "committed_at": committed_at,
            "commit_date": commit_date,
            "title": title,
            "summary": summary,
        }
        key = short_sha.lower()
        record = (entry, 1, idx)
        if key in index_by_sha:
            merged_records[index_by_sha[key]] = record
        else:
            index_by_sha[key] = len(merged_records)
            merged_records.append(record)

    merged_records.sort(
        key=lambda item: _changelog_sort_key(item[0], item[1], item[2], timezone_name),
        reverse=True,
    )
    return [entry for entry, _, _ in merged_records]


def render_changelog_section(merged_log: list[dict[str, str]]) -> list[str]:
    """Render the Change Log heading, persisted marker, and Markdown table."""
    if not merged_log:
        return []
    lines = [
        "",
        "### Change Log",
        encode_changelog_marker(merged_log),
        "| Commit | Commit Date | Title | Summary |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for row in merged_log:
        sha = str(row.get("sha", "")).strip()
        url = str(row.get("url", "")).strip()
        commit_cell = f"[`{sha}`]({url})" if url else f"`{sha}`"
        raw_date = str(row.get("commit_date", "")).strip()
        date_cell = f"`{raw_date}`" if raw_date and raw_date != "-" else "-"
        t = str(row.get("title", "")).replace("|", "\\|")
        title_cell = f"`{t}`" if t else "-"
        s = str(row.get("summary", "")).replace("|", "\\|")
        lines.append(f"| {commit_cell} | {date_cell} | {title_cell} | {s} |")
    return lines


def render_pr_summary_markdown(
    *,
    raw_output: str,
    included_count: int,
    skipped_count: int,
    total_additions: int,
    total_deletions: int,
    event_action: str = "opened",
    commits_for_run: list[dict[str, Any]] | None = None,
    existing_changelog: list[dict[str, str]] | None = None,
    repo_web_url: str = "",
    timezone_name: str = DEFAULT_TIMEZONE,
) -> str:
    """Render structured whole-PR summary JSON and cumulative per-commit Change Log into Markdown."""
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
        merged_log = merge_changelog(
            existing_entries=existing_changelog or [],
            commits_for_run=commits_for_run or [],
            model_commit_changes=[],
            event_action=event_action,
            repo_web_url=repo_web_url,
            timezone_name=timezone_name,
        )
        base_lines = [
            AUTO_SUMMARY_MARKER,
            "## Pull Request Summary",
            f"**Scope** {scope_line}",
            "",
            raw_output.strip(),
        ]
        base_lines.extend(render_changelog_section(merged_log))
        return "\n".join(base_lines) + "\n"

    pr_type = str(data.get("pr_type", "other")).strip() or "other"
    risk_raw = str(data.get("risk_level", "low")).strip().lower()
    risk_label = risk_raw if risk_raw in ("low", "medium", "high") else "medium"
    risk_reason = str(data.get("risk_reason", "")).strip()
    tldr = str(data.get("tldr", "")).strip()

    lines = [
        AUTO_SUMMARY_MARKER,
        "## Pull Request Summary",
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

    merged_log = merge_changelog(
        existing_entries=existing_changelog or [],
        commits_for_run=commits_for_run or [],
        model_commit_changes=data.get("commit_changes") or [],
        event_action=event_action,
        repo_web_url=repo_web_url,
        timezone_name=timezone_name,
    )
    lines.extend(render_changelog_section(merged_log))

    return "\n".join(lines) + "\n"


def format_mention_comment(
    *,
    review_markdown: str,
    trigger_mode: str,
    model: str,
    model_tier: str,
    hydrogen_mode: str = "canh-sat-chinh-ta",
    thinking_level: str,
    head_sha: str,
    reviewer_login: str,
    included_count: int,
    skipped_count: int,
) -> str:
    tier_lower = model_tier.strip().lower()
    marker = f"{MENTION_MARKER_PREFIX}canh-sat-chinh-ta -->"
    if tier_lower == "flash-lite":
        heading = "Pull Request Summary"
    else:
        heading = "CanhSatChinhTa (Grammar & AI Slop Check)"
    short_sha = head_sha[:8] if head_sha else "unknown"

    if trigger_mode == "manual":
        trigger_line = f"**Trigger** Manual run by @{reviewer_login or 'maintainer'} | **Commit** `{short_sha}`"
    else:
        trigger_line = f"**Trigger** Requested by @{reviewer_login or 'reviewer'} | **Commit** `{short_sha}`"

    scope_line = f"**Scope** {included_count} file(s) reviewed"
    if skipped_count:
        scope_line += f", {skipped_count} omitted"

    lines = [
        marker,
        f"## {heading}",
        f"{trigger_line} | {scope_line}",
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
            fail(
                f"ERROR: Failed to fetch PR #{pr_number} files (HTTP {status}): {body[:500]}",
                secrets_list=secrets_to_redact,
            )
        batch = json.loads(body)
        if not isinstance(batch, list) or not batch:
            break
        all_files.extend(item for item in batch if isinstance(item, dict))
        if len(batch) < 100:
            break
    return all_files


def _parse_api_commit(item: dict[str, Any]) -> dict[str, Any] | None:
    sha = str(item.get("sha", "")).strip()
    if not sha:
        return None
    commit_obj = item.get("commit") if isinstance(item.get("commit"), dict) else {}
    raw_msg = str(commit_obj.get("message", "") or "")
    msg = raw_msg.splitlines()[0].strip() if raw_msg else ""
    committed_at = str(
        ((commit_obj.get("committer") or {}).get("date"))
        or ((commit_obj.get("author") or {}).get("date"))
        or ""
    ).strip()
    html_url = str(item.get("html_url", "")).strip()
    return {
        "sha": sha,
        "message": msg,
        "committed_at": committed_at,
        "html_url": html_url,
    }


def fetch_pr_commits(
    *,
    api_url: str,
    repository: str,
    pr_number: str,
    github_token: str,
    http_call: HttpCall,
    secrets_to_redact: list[str],
) -> list[dict[str, Any]]:
    headers = _gh_headers(github_token)
    url = f"{api_url.rstrip('/')}/repos/{repository}/pulls/{pr_number}/commits?per_page=100"
    status, body = http_call("GET", url, headers, None)
    if status != 200:
        return []
    try:
        raw = json.loads(body)
    except json.JSONDecodeError:
        return []
    commits: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            parsed_commit = _parse_api_commit(item)
            if parsed_commit:
                commits.append(parsed_commit)
    return commits


def fetch_compare_diff(
    *,
    api_url: str,
    repository: str,
    before_sha: str,
    after_sha: str,
    github_token: str,
    http_call: HttpCall,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Fetch incremental files and commits between `before_sha` and `after_sha`."""
    if not before_sha or not after_sha or before_sha == after_sha or set(before_sha) == {"0"}:
        return [], [], False
    headers = _gh_headers(github_token)
    url = f"{api_url.rstrip('/')}/repos/{repository}/compare/{before_sha}...{after_sha}"
    status, body = http_call("GET", url, headers, None)
    if status != 200:
        return [], [], False
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        return [], [], False
    if not isinstance(parsed, dict):
        return [], [], False

    files = [f for f in (parsed.get("files") or []) if isinstance(f, dict)]
    commits: list[dict[str, Any]] = []
    for item in parsed.get("commits") or []:
        if not isinstance(item, dict):
            continue
        parsed_commit = _parse_api_commit(item)
        if parsed_commit:
            commits.append(parsed_commit)

    # When a single push contains multiple commits, enrich each commit with its changed filenames.
    if 1 < len(commits) <= 10:
        for c in commits:
            c_url = f"{api_url.rstrip('/')}/repos/{repository}/commits/{c['sha']}"
            c_status, c_body = http_call("GET", c_url, headers, None)
            if c_status == 200:
                try:
                    c_data = json.loads(c_body)
                    c["files"] = [
                        str(cf.get("filename", "")).strip()
                        for cf in (c_data.get("files") or [])
                        if isinstance(cf, dict) and cf.get("filename")
                    ]
                    if not c.get("html_url") and c_data.get("html_url"):
                        c["html_url"] = str(c_data["html_url"]).strip()
                    if not c.get("committed_at"):
                        enriched = _parse_api_commit(c_data) if isinstance(c_data, dict) else None
                        if enriched and enriched.get("committed_at"):
                            c["committed_at"] = enriched["committed_at"]
                except json.JSONDecodeError:
                    pass

    return files, commits, True


def find_existing_summary_comment(
    *,
    api_url: str,
    repository: str,
    pr_number: str,
    github_token: str,
    http_call: HttpCall,
    max_pages: int = 5,
) -> tuple[int | None, str]:
    headers = _gh_headers(github_token)
    for page in range(1, max_pages + 1):
        url = f"{api_url.rstrip('/')}/repos/{repository}/issues/{pr_number}/comments?per_page=100&page={page}"
        status, body = http_call("GET", url, headers, None)
        if status != 200:
            return None, ""
        try:
            comments = json.loads(body)
        except json.JSONDecodeError:
            return None, ""
        if not isinstance(comments, list) or not comments:
            break
        for c in comments:
            if not isinstance(c, dict):
                continue
            c_body = str(c.get("body", ""))
            if AUTO_SUMMARY_MARKER in c_body or LEGACY_AUTO_HYDROGEN_MARKER in c_body:
                return int(c["id"]), c_body
        if len(comments) < 100:
            break
    return None, ""


def post_or_update_pr_comment(
    *,
    api_url: str,
    repository: str,
    pr_number: str,
    github_token: str,
    comment_body: str,
    trigger_mode: str,
    existing_comment_id: int | None,
    http_call: HttpCall,
    secrets_to_redact: list[str],
) -> str:
    headers = _gh_headers(github_token)
    base_comments_url = f"{api_url.rstrip('/')}/repos/{repository}/issues/{pr_number}/comments"

    target_id = existing_comment_id
    if target_id is None and trigger_mode == "pr-created":
        target_id, _ = find_existing_summary_comment(
            api_url=api_url,
            repository=repository,
            pr_number=pr_number,
            github_token=github_token,
            http_call=http_call,
        )

    payload = json.dumps({"body": comment_body}).encode("utf-8")
    if target_id is not None:
        patch_url = f"{api_url.rstrip('/')}/repos/{repository}/issues/comments/{target_id}"
        status, resp_body = http_call("PATCH", patch_url, headers, payload)
    else:
        status, resp_body = http_call("POST", base_comments_url, headers, payload)

    if status not in (200, 201):
        fail(
            f"ERROR: Failed to post PR comment on #{pr_number} (HTTP {status}): {resp_body[:500]}",
            secrets_list=secrets_to_redact,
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
    event_action: str = "",
    before_sha: str = "",
    after_sha: str = "",
    model: str,
    model_tier: str,
    hydrogen_mode: str = "canh-sat-chinh-ta",
    summary_model: str = "gemini-3.5-flash-lite",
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
    slop_rules_file: str = ".github/ai-slop-rules.md",
    repo_rules_file: str,
    custom_instructions: str,
    review_language: str,
    timezone_name: str = DEFAULT_TIMEZONE,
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
        fail("ERROR: Missing GITHUB_TOKEN.", secrets_list=secrets_list)

    if not pr_number or not pr_number.strip().isdigit():
        fail("ERROR: A valid open pull request number is required (never run before a PR is created).", secrets_list=secrets_list)

    pr_url = f"{api_url.rstrip('/')}/repos/{repository}/pulls/{pr_number}"
    status, pr_body_raw = sender("GET", pr_url, _gh_headers(github_token), None)
    if status != 200:
        fail(
            f"ERROR: Failed to fetch PR #{pr_number} metadata (HTTP {status}): {pr_body_raw[:500]}",
            secrets_list=secrets_list,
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

    is_summary_run = trigger_mode == "pr-created" or (
        trigger_mode == "manual" and model_tier.strip().lower() == "flash-lite"
    )
    used_incremental = False
    incremental_diff_bundle = ""
    commits_for_run: list[dict[str, Any]] = []
    if is_summary_run and event_action.strip().lower() == "synchronize":
        inc_files, inc_commits, compare_ok = fetch_compare_diff(
            api_url=api_url,
            repository=repository,
            before_sha=before_sha,
            after_sha=after_sha or str((pr_data.get("head") or {}).get("sha", "")).strip(),
            github_token=github_token,
            http_call=sender,
        )
        if compare_ok:
            commits_for_run = inc_commits
            used_incremental = True
            if inc_files:
                incremental_diff_bundle, _, _, _, _ = build_diff_bundle(
                    inc_files,
                    include_globs=include_globs,
                    exclude_globs=exclude_globs,
                    max_files=max_files,
                    max_diff_chars=max(20000, max_diff_chars // 2),
                )
        else:
            commits_for_run = fetch_pr_commits(
                api_url=api_url,
                repository=repository,
                pr_number=pr_number,
                github_token=github_token,
                http_call=sender,
                secrets_to_redact=secrets_list,
            )
    elif is_summary_run:
        commits_for_run = fetch_pr_commits(
            api_url=api_url,
            repository=repository,
            pr_number=pr_number,
            github_token=github_token,
            http_call=sender,
            secrets_to_redact=secrets_list,
        )
        if not commits_for_run:
            head_sha_fallback = str((pr_data.get("head") or {}).get("sha", "")).strip()
            if head_sha_fallback:
                commits_for_run = [
                    {
                        "sha": head_sha_fallback,
                        "message": str(pr_data.get("title", "")).strip(),
                        "committed_at": str(pr_data.get("updated_at") or pr_data.get("created_at") or "").strip(),
                        "html_url": "",
                    }
                ]

    selected_model, selected_tier = resolve_summary_model(
        requested_model=model,
        requested_tier=model_tier,
        trigger_mode="pr-created" if is_summary_run else trigger_mode,
        summary_model=summary_model,
    )

    summary_rules = load_summary_rules(summary_rules_file)
    slop_rules = "" if is_summary_run else load_slop_rules(slop_rules_file)
    repo_rules = load_text_file(repo_rules_file)
    context_bundle = load_context_files(context_files or [])
    system_instruction, user_prompt = build_prompts(
        pr_data=pr_data,
        diff_bundle=diff_bundle,
        incremental_diff_bundle=incremental_diff_bundle,
        trigger_mode=trigger_mode,
        event_action=event_action,
        before_sha=before_sha,
        after_sha=after_sha or str((pr_data.get("head") or {}).get("sha", "")).strip(),
        used_incremental=used_incremental,
        commits_for_run=commits_for_run,
        model_tier=selected_tier,
        hydrogen_mode=hydrogen_mode,
        reviewer_login=reviewer_login,
        reviewer_prompt=reviewer_prompt,
        comment_context=comment_context,
        summary_rules=summary_rules,
        slop_rules=slop_rules,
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
        fail("ERROR: Missing GEMINI_API_KEY secret.", secrets_list=secrets_list)

    existing_comment_id: int | None = None
    existing_changelog: list[dict[str, str]] = []
    if is_summary_run:
        existing_comment_id, existing_body = find_existing_summary_comment(
            api_url=api_url,
            repository=repository,
            pr_number=pr_number,
            github_token=github_token,
            http_call=sender,
        )
        if existing_body:
            existing_changelog = extract_existing_changelog(existing_body)

    response_schema = PR_SUMMARY_SCHEMA if is_summary_run else None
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
    repo_web_url = resolve_repo_web_url(pr_data, repository)
    if is_summary_run:
        formatted_comment = render_pr_summary_markdown(
            raw_output=raw_output,
            included_count=len(included_files),
            skipped_count=len(skipped_files),
            total_additions=total_additions,
            total_deletions=total_deletions,
            event_action=event_action or "opened",
            commits_for_run=commits_for_run,
            existing_changelog=existing_changelog,
            repo_web_url=repo_web_url,
            timezone_name=timezone_name,
        )
    else:
        formatted_comment = format_mention_comment(
            review_markdown=raw_output,
            trigger_mode=trigger_mode,
            model=selected_model,
            model_tier=selected_tier,
            hydrogen_mode=hydrogen_mode or "canh-sat-chinh-ta",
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
        trigger_mode="pr-created" if is_summary_run else trigger_mode,
        existing_comment_id=existing_comment_id,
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
        event_action=os.environ.get("INPUT_EVENT_ACTION", "").strip(),
        before_sha=os.environ.get("INPUT_BEFORE_SHA", "").strip(),
        after_sha=os.environ.get("INPUT_AFTER_SHA", "").strip(),
        model=os.environ.get("INPUT_MODEL", "").strip(),
        model_tier=os.environ.get("INPUT_MODEL_TIER", "flash-lite").strip(),
        hydrogen_mode=os.environ.get("INPUT_HYDROGEN_MODE", "canh-sat-chinh-ta").strip(),
        summary_model=os.environ.get("INPUT_SUMMARY_MODEL", "gemini-3.5-flash-lite").strip()
        or "gemini-3.5-flash-lite",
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
        slop_rules_file=os.environ.get("INPUT_SLOP_RULES_FILE", ".github/ai-slop-rules.md").strip(),
        repo_rules_file=os.environ.get("INPUT_REPO_RULES_FILE", ".github/ai-review-rules.md").strip(),
        custom_instructions=os.environ.get("INPUT_CUSTOM_INSTRUCTIONS", "").strip(),
        review_language=os.environ.get("INPUT_REVIEW_LANGUAGE", "English").strip() or "English",
        timezone_name=os.environ.get("INPUT_TIMEZONE", DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE,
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
