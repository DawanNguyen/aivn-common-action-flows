#!/usr/bin/env python3
"""Check BibTeX references for DOI/URL presence and link/DOI accessibility.

Procedure:
  (1) Check every reference in each target folder's .bib file(s) for non-empty `doi` or `url`.
      Record all references missing both `doi` and `url`.
  (2) For every reference having `doi` and/or `url`, verify each DOI (via DOI Handle API)
      and each URL (via HTTP HEAD with GET fallback) exists and is accessible.
  Write a full summary report to stdout / $GITHUB_STEP_SUMMARY.
  Exit non-zero if any reference lacks both `doi` and `url` OR any `doi`/`url` is inaccessible.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

SKIP_ENTRY_TYPES = {"comment", "preamble", "string"}
DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
DOI_URL_RE = re.compile(r"^https?://(?:dx\.)?doi\.org/(.+)$", re.IGNORECASE)
USER_AGENT = (
    "Mozilla/5.0 (compatible; AIVN-Reference-Checker/1.0; +https://github.com/DawanNguyen/aivn-common-action-flows)"
)


@dataclass
class BibEntry:
    bib_file: str
    key: str
    entry_type: str
    doi: str
    url: str


@dataclass
class LinkCheckResult:
    bib_file: str
    key: str
    kind: str  # "doi" or "url"
    value: str
    ok: bool
    detail: str


def clean_bib_value(raw: str) -> str:
    """Normalize a BibTeX field value (strip braces/quotes, whitespace, and LaTeX escapes)."""
    val = raw.strip()
    while len(val) >= 2 and ((val[0] == "{" and val[-1] == "}") or (val[0] == '"' and val[-1] == '"')):
        val = val[1:-1].strip()
    if val.startswith("\\url{") and val.endswith("}"):
        val = val[5:-1].strip()
    # Unescape common BibTeX URL/DOI escapes such as \_ \% \& \#
    val = re.sub(r"\\([_%&#~])", r"\1", val)
    val = re.sub(r"\s+", "", val)
    return val


def parse_bibtex_entries(bib_text: str, bib_label: str) -> list[BibEntry]:
    """Parse BibTeX entries and extract `doi` and `url` fields without external dependencies."""
    entries: list[BibEntry] = []
    n = len(bib_text)
    i = 0

    while i < n:
        at_idx = bib_text.find("@", i)
        if at_idx == -1:
            break
        # Skip % comments on the same line preceding @
        line_start = bib_text.rfind("\n", 0, at_idx) + 1
        prefix = bib_text[line_start:at_idx]
        if "%" in prefix:
            i = bib_text.find("\n", at_idx)
            if i == -1:
                break
            continue

        m = re.match(r"@([A-Za-z]+)\s*([{(])", bib_text[at_idx:])
        if not m:
            i = at_idx + 1
            continue

        entry_type = m.group(1).lower()
        open_ch = m.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        pos = at_idx + m.end()

        # Find matching closing delimiter for the entry
        depth = 1
        in_quote = False
        escaped = False
        body_start = pos
        while pos < n and depth > 0:
            ch = bib_text[pos]
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"' and depth == 1:
                in_quote = not in_quote
            elif not in_quote:
                if ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
            pos += 1

        body = bib_text[body_start : pos - 1]
        i = pos

        if entry_type in SKIP_ENTRY_TYPES:
            continue

        comma_idx = body.find(",")
        if comma_idx == -1:
            continue
        key = body[:comma_idx].strip()
        if not key:
            continue

        fields = parse_bibtex_fields(body[comma_idx + 1 :])
        doi = clean_bib_value(fields.get("doi", ""))
        url = clean_bib_value(fields.get("url", ""))
        entries.append(BibEntry(bib_file=bib_label, key=key, entry_type=entry_type, doi=doi, url=url))

    return entries


def parse_bibtex_fields(fields_text: str) -> dict[str, str]:
    """Parse `name = value` pairs inside a BibTeX entry body."""
    fields: dict[str, str] = {}
    n = len(fields_text)
    i = 0

    while i < n:
        while i < n and fields_text[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        if fields_text[i] == "%":
            nl = fields_text.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue

        name_start = i
        while i < n and (fields_text[i].isalnum() or fields_text[i] in "_-"):
            i += 1
        field_name = fields_text[name_start:i].strip().lower()
        if not field_name:
            i += 1
            continue

        while i < n and fields_text[i] in " \t\r\n":
            i += 1
        if i >= n or fields_text[i] != "=":
            continue
        i += 1  # skip '='
        while i < n and fields_text[i] in " \t\r\n":
            i += 1
        if i >= n:
            break

        # Read field value (braced, quoted, or bare token)
        if fields_text[i] == "{":
            val_start = i
            depth = 1
            i += 1
            escaped = False
            while i < n and depth > 0:
                ch = fields_text[i]
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                i += 1
            val = fields_text[val_start:i]
        elif fields_text[i] == '"':
            val_start = i
            i += 1
            depth = 0
            escaped = False
            while i < n:
                ch = fields_text[i]
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == "{":
                    depth += 1
                elif ch == "}" and depth > 0:
                    depth -= 1
                elif ch == '"' and depth == 0:
                    i += 1
                    break
                i += 1
            val = fields_text[val_start:i]
        else:
            val_start = i
            while i < n and fields_text[i] not in ",\r\n":
                i += 1
            val = fields_text[val_start:i].strip()

        fields[field_name] = val

    return fields


def normalize_doi(doi: str) -> str:
    return DOI_PREFIX_RE.sub("", doi.strip()).strip()


def check_doi_exists(doi: str, timeout: float = 15.0) -> tuple[bool, str]:
    """Verify DOI existence via the official DOI Foundation Handle API."""
    clean = normalize_doi(doi)
    if not clean or "/" not in clean:
        return False, f"Invalid DOI format: '{doi}'"

    encoded = urllib.parse.quote(clean, safe="/")
    api_url = f"https://doi.org/api/handles/{encoded}"
    req = urllib.request.Request(api_url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})

    last_err = ""
    for _ in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                rc = payload.get("responseCode")
                if status == 200 and rc == 1:
                    return True, "DOI resolved (Handle API)"
                return False, f"DOI not found (responseCode={rc})"
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return False, "DOI not found (HTTP 404)"
            last_err = f"HTTP {exc.code}"
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}: {exc}"
    return False, f"DOI check failed ({last_err})"


def check_url_accessible(url: str, timeout: float = 15.0) -> tuple[bool, str]:
    """Verify URL accessibility (DOI URLs use Handle API; general URLs use HEAD then GET fallback)."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False, f"Invalid URL format: '{url}'"

    # Resolve doi.org URLs through the official Handle API to avoid publisher Cloudflare false 403s.
    doi_match = DOI_URL_RE.match(url)
    if doi_match:
        return check_doi_exists(doi_match.group(1), timeout=timeout)

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
    }

    last_err = ""
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if 200 <= status < 400:
                    return True, f"HTTP {status}"
                last_err = f"HTTP {status}"
        except urllib.error.HTTPError as exc:
            last_err = f"HTTP {exc.code}"
            # Retry with GET when HEAD is rejected (400/403/405/501).
            if method == "HEAD" and exc.code in (400, 403, 405, 501):
                continue
            if exc.code in (404, 410):
                return False, f"HTTP {exc.code}"
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}: {exc}"
            if method == "HEAD":
                continue
    return False, f"URL inaccessible ({last_err})"


def audit_entries(
    entries: list[BibEntry],
    doi_checker: Callable[[str], tuple[bool, str]] = check_doi_exists,
    url_checker: Callable[[str], tuple[bool, str]] = check_url_accessible,
    max_workers: int = 10,
) -> tuple[list[BibEntry], list[BibEntry], list[LinkCheckResult]]:
    """Classify entries by DOI/URL presence and verify all present DOIs and URLs."""
    with_ref: list[BibEntry] = []
    without_ref: list[BibEntry] = []

    for entry in entries:
        if entry.doi or entry.url:
            with_ref.append(entry)
        else:
            without_ref.append(entry)

    # Deduplicate network checks by (kind, normalized_value) while reporting per-entry results.
    unique_checks: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for entry in with_ref:
        if entry.doi:
            task = ("doi", entry.doi)
            if task not in seen:
                seen.add(task)
                unique_checks.append(task)
        if entry.url:
            task = ("url", entry.url)
            if task not in seen:
                seen.add(task)
                unique_checks.append(task)

    cache: dict[tuple[str, str], tuple[bool, str]] = {}

    def _run_one(item: tuple[str, str]) -> tuple[tuple[str, str], tuple[bool, str]]:
        kind, val = item
        if kind == "doi":
            return item, doi_checker(val)
        return item, url_checker(val)

    if unique_checks:
        workers = max(1, min(max_workers, len(unique_checks)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            for item, outcome in pool.map(_run_one, unique_checks):
                cache[item] = outcome

    link_results: list[LinkCheckResult] = []
    for entry in with_ref:
        if entry.doi:
            ok, detail = cache[("doi", entry.doi)]
            link_results.append(LinkCheckResult(entry.bib_file, entry.key, "doi", entry.doi, ok, detail))
        if entry.url:
            ok, detail = cache[("url", entry.url)]
            link_results.append(LinkCheckResult(entry.bib_file, entry.key, "url", entry.url, ok, detail))

    return with_ref, without_ref, link_results


def discover_bib_files(repo_root: Path, target_folders: list[str]) -> list[Path]:
    bib_files: list[Path] = []
    for rel_folder in target_folders:
        folder = (repo_root / rel_folder).resolve()
        if not folder.is_dir():
            continue
        for entry in sorted(folder.iterdir(), key=lambda p: p.name):
            if entry.is_file() and entry.suffix.lower() == ".bib":
                bib_files.append(entry)
    return bib_files


def format_summary(
    bib_files: list[str],
    entries: list[BibEntry],
    with_ref: list[BibEntry],
    without_ref: list[BibEntry],
    link_results: list[LinkCheckResult],
) -> str:
    total_refs = len(entries)
    both_count = sum(1 for e in with_ref if e.doi and e.url)
    doi_only_count = sum(1 for e in with_ref if e.doi and not e.url)
    url_only_count = sum(1 for e in with_ref if e.url and not e.doi)

    doi_results = [r for r in link_results if r.kind == "doi"]
    url_results = [r for r in link_results if r.kind == "url"]
    accessible_total = sum(1 for r in link_results if r.ok)
    inaccessible_results = [r for r in link_results if not r.ok]

    doi_ok = sum(1 for r in doi_results if r.ok)
    doi_bad = len(doi_results) - doi_ok
    url_ok = sum(1 for r in url_results if r.ok)
    url_bad = len(url_results) - url_ok

    passed = (len(without_ref) == 0) and (len(inaccessible_results) == 0)

    lines = [
        "## Check References Summary",
        "",
        f"- **BibTeX file(s) scanned:** {', '.join(f'`{f}`' for f in bib_files) if bib_files else '_None_'}",
        f"- **Overall status:** **{'PASS' if passed else 'FAIL'}**",
        "",
        "### Overview",
        "",
        "| Metric | Count |",
        "| :--- | :---: |",
        f"| Total references | {total_refs} |",
        f"| References with `doi` or `url` | {len(with_ref)} (both: {both_count}, `doi` only: {doi_only_count}, `url` only: {url_only_count}) |",
        f"| References missing both `doi` and `url` | **{len(without_ref)}** |",
        f"| Total `doi` / `url` checked | {len(link_results)} (`doi`: {len(doi_results)}, `url`: {len(url_results)}) |",
        f"| Accessible / existed `doi` & `url` | {accessible_total} (`doi`: {doi_ok}, `url`: {url_ok}) |",
        f"| Inaccessible / missing `doi` & `url` | **{len(inaccessible_results)}** (`doi`: {doi_bad}, `url`: {url_bad}) |",
    ]

    if without_ref:
        lines.extend(
            [
                "",
                f"### Step (1) Failed: References Missing `doi` and `url` ({len(without_ref)})",
                "",
                "| File | Citation Key | Type |",
                "| :--- | :--- | :--- |",
            ]
        )
        for e in without_ref:
            lines.append(f"| `{e.bib_file}` | `{e.key}` | `{e.entry_type}` |")

    if inaccessible_results:
        lines.extend(
            [
                "",
                f"### Step (2) Failed: Inaccessible `doi` / `url` ({len(inaccessible_results)})",
                "",
                "| File | Citation Key | Field | Value | Reason |",
                "| :--- | :--- | :---: | :--- | :--- |",
            ]
        )
        for r in inaccessible_results:
            lines.append(f"| `{r.bib_file}` | `{r.key}` | `{r.kind}` | `{r.value}` | {r.detail} |")

    return "\n".join(lines) + "\n"


def emit_annotations(without_ref: list[BibEntry], inaccessible: list[LinkCheckResult]) -> None:
    for e in without_ref[:15]:
        print(
            f"::error title=Missing DOI/URL ({e.key})::Reference '{e.key}' in {e.bib_file} has neither doi nor url.",
            flush=True,
        )
    for r in inaccessible[:15]:
        safe_detail = r.detail.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(
            f"::error title=Inaccessible {r.kind.upper()} ({r.key})::{r.kind}='{r.value}' in {r.bib_file}: {safe_detail}",
            flush=True,
        )


def write_summary(text: str) -> None:
    print(text)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check BibTeX references for DOI/URL presence and accessibility.")
    parser.add_argument("--repo-root", default=".", help="Path to repository root")
    parser.add_argument("--target-folders-json", required=True, help="JSON list of target folders")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout in seconds")
    parser.add_argument("--max-workers", type=int, default=10, help="Concurrent HTTP workers")
    args = parser.parse_args()

    repo_root = Path(args.repo_root).resolve()
    target_folders: list[str] = json.loads(args.target_folders_json)
    bib_paths = discover_bib_files(repo_root, target_folders)

    if not bib_paths:
        write_summary("## Check References Summary\n\n_No `.bib` files found in target folder(s); skipped._\n")
        return 0

    all_entries: list[BibEntry] = []
    bib_labels: list[str] = []
    for bib_path in bib_paths:
        rel_label = bib_path.relative_to(repo_root).as_posix()
        bib_labels.append(rel_label)
        text = bib_path.read_text(encoding="utf-8", errors="replace")
        all_entries.extend(parse_bibtex_entries(text, rel_label))

    with_ref, without_ref, link_results = audit_entries(
        all_entries,
        doi_checker=lambda d: check_doi_exists(d, timeout=args.timeout),
        url_checker=lambda u: check_url_accessible(u, timeout=args.timeout),
        max_workers=args.max_workers,
    )

    inaccessible = [r for r in link_results if not r.ok]
    summary = format_summary(bib_labels, all_entries, with_ref, without_ref, link_results)
    write_summary(summary)

    if without_ref or inaccessible:
        emit_annotations(without_ref, inaccessible)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
