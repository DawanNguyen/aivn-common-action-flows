#!/usr/bin/env python3
"""Publish built LaTeX EPUB3 files to a target branch (e.g. `page` for GitHub Pages) without disturbing existing files."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

PERMITTED_SOURCE_BRANCHES = ("main", "master")


def parse_bool(raw: str) -> bool:
    return raw.strip().lower() in ("1", "true", "yes", "on")


def detect_object_format(source_sha: str) -> str:
    """Return 'sha256' for 64-hex SHA-256 repositories, else env override or 'sha1'."""
    cleaned = source_sha.strip()
    if len(cleaned) == 64 and all(ch in "0123456789abcdefABCDEF" for ch in cleaned):
        return "sha256"
    env_hash = os.environ.get("GIT_DEFAULT_HASH", "").strip().lower()
    if env_hash in ("sha1", "sha256"):
        return env_hash
    return "sha1"


def remove_tree(path: Path) -> None:
    """Remove a directory tree cleanly, handling read-only `.git/objects` files on Windows."""
    if not path.exists():
        return

    def _handle_readonly(func, target, _exc):
        os.chmod(target, stat.S_IWRITE)
        func(target)

    shutil.rmtree(path, onerror=_handle_readonly)


def sanitize_rel_parts(raw: str) -> list[str]:
    """Split a relative path into safe POSIX path segments (rejecting traversal)."""
    cleaned = raw.strip().replace("\\", "/").strip("/")
    if not cleaned or cleaned == ".":
        return []
    parts: list[str] = []
    for segment in cleaned.split("/"):
        seg = segment.strip()
        if not seg or seg == ".":
            continue
        if seg == "..":
            raise ValueError(f"Path traversal ('..') is not allowed in path: {raw}")
        safe_seg = re.sub(r"[^A-Za-z0-9._-]+", "_", seg).strip("_")
        if safe_seg:
            parts.append(safe_seg)
    return parts


def sanitize_manifest_filename(raw: str) -> str:
    cleaned = raw.strip().replace("\\", "/")
    if not cleaned or "/" in cleaned or cleaned in (".", ".."):
        raise ValueError(f"Invalid manifest filename: {raw!r}")
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", cleaned).strip("_")
    if not safe or not safe.endswith(".json"):
        raise ValueError(f"Manifest filename must end with '.json': {raw!r}")
    return safe


def sanitize_output(text: str, secrets_to_redact: list[str]) -> str:
    redacted = text
    for secret in secrets_to_redact:
        if secret:
            redacted = redacted.replace(secret, "***")
    return redacted


def enforce_branch_guards(current_branch: str, allowed_branch: str, target_branch: str) -> None:
    target = target_branch.strip()
    current = current_branch.strip()
    allowed = allowed_branch.strip()

    if not target:
        raise SystemExit("ERROR: target-branch must not be empty.")
    if not current:
        raise SystemExit("ERROR: current-branch must not be empty.")
    if allowed not in PERMITTED_SOURCE_BRANCHES:
        raise SystemExit(
            f"ERROR: allowed-branch must be one of {list(PERMITTED_SOURCE_BRANCHES)}, "
            f"got '{allowed}'."
        )
    if current not in PERMITTED_SOURCE_BRANCHES or current != allowed:
        raise SystemExit(
            f"ERROR: Publishing EPUBs is only allowed from branch '{allowed}' "
            f"(main/master only), but current branch is '{current}'."
        )
    if target in PERMITTED_SOURCE_BRANCHES or target == current:
        raise SystemExit(
            f"ERROR: target-branch ('{target}') must not be 'main', 'master', or the source branch ('{current}') "
            "so compiled EPUBs are never committed onto a development branch."
        )


def run_git(
    args: list[str],
    cwd: Path,
    secrets_to_redact: list[str],
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        cwd=str(cwd),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )
    if check and proc.returncode != 0:
        err = sanitize_output((proc.stderr or proc.stdout).strip(), secrets_to_redact)
        raise SystemExit(f"ERROR: git {args[0]} failed (code {proc.returncode}):\n{err}")
    return proc


def collect_epubs(source_dir: Path) -> list[Path]:
    if not source_dir.is_dir():
        return []
    return sorted((p for p in source_dir.rglob("*.epub") if p.is_file()), key=lambda p: p.as_posix())


def read_epub_metadata(epub_path: Path) -> dict[str, Any]:
    """Extract basic OPF metadata (title, authors, lang, chapter_count) from an EPUB3 archive."""
    meta: dict[str, Any] = {"title": "", "authors": "", "lang": "", "chapter_count": 0}
    try:
        with zipfile.ZipFile(epub_path, "r") as zf:
            names = set(zf.namelist())
            if "META-INF/container.xml" not in names:
                return meta
            container_root = ET.fromstring(zf.read("META-INF/container.xml"))
            opf_path = ""
            for elem in container_root.iter():
                if elem.tag.endswith("rootfile") and elem.attrib.get("full-path"):
                    opf_path = elem.attrib["full-path"]
                    break
            if not opf_path or opf_path not in names:
                return meta

            opf_root = ET.fromstring(zf.read(opf_path))
            titles: list[str] = []
            creators: list[str] = []
            langs: list[str] = []
            chapters = 0
            for elem in opf_root.iter():
                local = elem.tag.split("}")[-1].lower()
                text = (elem.text or "").strip()
                if local == "title" and text:
                    titles.append(text)
                elif local == "creator" and text:
                    creators.append(text)
                elif local == "language" and text:
                    langs.append(text)
                elif local == "itemref":
                    chapters += 1

            if titles:
                meta["title"] = titles[0]
            if creators:
                meta["authors"] = ", ".join(creators)
            if langs:
                meta["lang"] = langs[0]
            meta["chapter_count"] = chapters
    except (zipfile.BadZipFile, ET.ParseError, KeyError, OSError):
        pass
    return meta


def build_manifest_entries(root_dir: Path, export_root_rel: Path) -> list[dict[str, Any]]:
    """Index all EPUB files currently stored under `<root_dir>/<export_root_rel>`."""
    export_dir = root_dir / export_root_rel
    if not export_dir.is_dir():
        return []

    entries: list[dict[str, Any]] = []
    for epub in sorted((p for p in export_dir.rglob("*.epub") if p.is_file()), key=lambda p: p.as_posix()):
        rel_from_repo = epub.relative_to(root_dir).as_posix()
        rel_from_export = epub.relative_to(export_dir).as_posix()
        parent_rel = Path(rel_from_export).parent.as_posix()
        folder = "" if parent_rel in ("", ".") else parent_rel
        opf_meta = read_epub_metadata(epub)
        entry: dict[str, Any] = {
            "path": rel_from_repo,
            "relative_path": rel_from_export,
            "folder": folder,
            "filename": epub.name,
            "stem": epub.stem,
            "format": "epub",
            "size_bytes": epub.stat().st_size,
        }
        if opf_meta["title"]:
            entry["title"] = opf_meta["title"]
        if opf_meta["authors"]:
            entry["authors"] = opf_meta["authors"]
        if opf_meta["lang"]:
            entry["lang"] = opf_meta["lang"]
        if opf_meta["chapter_count"]:
            entry["chapter_count"] = opf_meta["chapter_count"]
        entries.append(entry)
    return entries


def build_manifest_payload(
    root_dir: Path,
    export_root_rel: Path,
    target_branch: str,
    current_branch: str,
    source_sha: str,
) -> dict[str, Any]:
    entries = build_manifest_entries(root_dir, export_root_rel)
    return {
        "format": "epub",
        "export_root": export_root_rel.as_posix(),
        "target_branch": target_branch,
        "source_branch": current_branch,
        "source_sha": source_sha,
        "count": len(entries),
        "files": entries,
    }


def manifest_needs_update(manifest_path: Path, new_payload: dict[str, Any], epubs_changed: bool) -> bool:
    if epubs_changed or not manifest_path.is_file():
        return True
    try:
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    return (
        existing.get("format") != new_payload["format"]
        or existing.get("export_root") != new_payload["export_root"]
        or existing.get("target_branch") != new_payload["target_branch"]
        or existing.get("files") != new_payload["files"]
    )


def derive_github_pages_base(server_url: str, repository: str) -> str:
    if not repository or "/" not in repository:
        return ""
    parsed = urllib.parse.urlparse(server_url.strip())
    if parsed.netloc.lower() != "github.com":
        return ""
    owner, repo = repository.split("/", 1)
    if not owner or not repo:
        return ""
    if repo.lower() == f"{owner.lower()}.github.io":
        return f"https://{owner}.github.io"
    return f"https://{owner}.github.io/{repo}"


def build_publish_summary(
    title: str,
    status_line: str,
    server_url: str,
    repository: str,
    target_branch: str,
    current_branch: str,
    source_sha: str,
    rel_paths: list[str],
    manifest_rel: str = "",
) -> str:
    base = server_url.rstrip("/")
    pages_base = derive_github_pages_base(server_url, repository)

    lines = [
        f"## {title}",
        "",
        f"- **Source:** `{current_branch}` (`{source_sha[:8]}`)",
        f"- **Target branch:** `{target_branch}`",
        f"- **Status:** {status_line}",
    ]
    if manifest_rel:
        lines.append(f"- **Manifest:** `{manifest_rel}`")

    if rel_paths:
        lines.append("")
        if pages_base:
            lines.extend(
                [
                    "| Published Path | View on GitHub | Direct Download | GitHub Pages |",
                    "| :--- | :---: | :---: | :---: |",
                ]
            )
        else:
            lines.extend(
                [
                    "| Published Path | View on GitHub | Direct Download |",
                    "| :--- | :---: | :---: |",
                ]
            )
        for rel in rel_paths:
            quoted = urllib.parse.quote(rel, safe="/@._-")
            blob_url = f"{base}/{repository}/blob/{target_branch}/{quoted}"
            raw_url = f"{base}/{repository}/raw/{target_branch}/{quoted}"
            if pages_base:
                pages_url = f"{pages_base}/{quoted}"
                lines.append(
                    f"| `{rel}` | [Open EPUB]({blob_url}) | [Download]({raw_url}) | [Pages EPUB]({pages_url}) |"
                )
            else:
                lines.append(f"| `{rel}` | [Open EPUB]({blob_url}) | [Download]({raw_url}) |")

    return "\n".join(lines) + "\n"


def write_summary(text: str) -> None:
    print(text)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")


def publish_epubs(
    source_dir: Path,
    work_dir: Path,
    target_branch: str,
    export_root: str,
    allowed_branch: str,
    current_branch: str,
    source_sha: str,
    github_token: str,
    repository: str,
    server_url: str = "https://github.com",
    generate_manifest: bool = True,
    manifest_filename: str = "epub-manifest.json",
    dry_run: bool = False,
    remote_url_override: str = "",
) -> int:
    enforce_branch_guards(current_branch, allowed_branch, target_branch)

    epubs = collect_epubs(source_dir)
    if not epubs:
        write_summary(
            "## Publish EPUB\n\n"
            f"- **Source:** `{current_branch}` (`{source_sha[:8]}`)\n"
            f"- **Target branch:** `{target_branch}`\n"
            "- **Status:** Skipped (no compiled `.epub` files found to publish).\n"
        )
        return 0

    export_root_parts = sanitize_rel_parts(export_root) or ["build"]
    export_root_rel = Path(*export_root_parts)
    rel_paths = [p.relative_to(source_dir).as_posix() for p in epubs]
    safe_manifest_name = sanitize_manifest_filename(manifest_filename) if generate_manifest else ""
    manifest_rel = (export_root_rel / safe_manifest_name).as_posix() if generate_manifest else ""

    if dry_run:
        remove_tree(work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)
        for src, rel in zip(epubs, rel_paths):
            dest = work_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        if generate_manifest:
            payload = build_manifest_payload(work_dir, export_root_rel, target_branch, current_branch, source_sha)
            manifest_path = work_dir / manifest_rel
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        write_summary(
            build_publish_summary(
                title="Publish EPUB (Dry Run)",
                status_line=f"Staged {len(rel_paths)} EPUB(s) locally; push skipped (`dry_run=true`).",
                server_url=server_url,
                repository=repository,
                target_branch=target_branch,
                current_branch=current_branch,
                source_sha=source_sha,
                rel_paths=rel_paths,
                manifest_rel=manifest_rel,
            )
        )
        return 0

    secrets_to_redact = [github_token]
    if remote_url_override:
        remote_url = remote_url_override
    else:
        if not github_token.strip():
            raise SystemExit("ERROR: Missing required github-token for pushing to target branch.")
        if not repository.strip():
            raise SystemExit("ERROR: Missing required repository (owner/repo).")
        host = server_url.replace("https://", "").replace("http://", "").rstrip("/")
        remote_url = f"https://x-access-token:{github_token}@{host}/{repository}.git"

    object_format = detect_object_format(source_sha)
    last_err = ""
    for attempt in range(1, 4):
        remove_tree(work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)

        run_git(["init", f"--object-format={object_format}"], cwd=work_dir, secrets_to_redact=secrets_to_redact)
        run_git(["config", "user.name", "github-actions[bot]"], cwd=work_dir, secrets_to_redact=secrets_to_redact)
        run_git(
            ["config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"],
            cwd=work_dir,
            secrets_to_redact=secrets_to_redact,
        )
        run_git(["remote", "add", "origin", remote_url], cwd=work_dir, secrets_to_redact=secrets_to_redact)

        remote_exists = (
            run_git(
                ["ls-remote", "--exit-code", "--heads", "origin", target_branch],
                cwd=work_dir,
                secrets_to_redact=secrets_to_redact,
                check=False,
            ).returncode
            == 0
        )
        if remote_exists:
            run_git(
                ["fetch", "--depth=1", "origin", target_branch],
                cwd=work_dir,
                secrets_to_redact=secrets_to_redact,
            )
            run_git(
                ["checkout", "-B", target_branch, "FETCH_HEAD"],
                cwd=work_dir,
                secrets_to_redact=secrets_to_redact,
            )
        else:
            run_git(["checkout", "--orphan", target_branch], cwd=work_dir, secrets_to_redact=secrets_to_redact)
            run_git(["rm", "-rf", "."], cwd=work_dir, secrets_to_redact=secrets_to_redact, check=False)

        # Copy ONLY the newly compiled EPUBs; preserve existing HTML/CSS/JS, PDFs, manifest.json, and other EPUBs.
        for src, rel in zip(epubs, rel_paths):
            dest = work_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)

        run_git(["add", "-f", "--", *rel_paths], cwd=work_dir, secrets_to_redact=secrets_to_redact)
        staged_epubs = run_git(
            ["diff", "--cached", "--name-only"],
            cwd=work_dir,
            secrets_to_redact=secrets_to_redact,
        ).stdout.strip()
        epubs_changed = bool(staged_epubs)

        if generate_manifest:
            payload = build_manifest_payload(work_dir, export_root_rel, target_branch, current_branch, source_sha)
            manifest_path = work_dir / manifest_rel
            if manifest_needs_update(manifest_path, payload, epubs_changed):
                manifest_path.parent.mkdir(parents=True, exist_ok=True)
                manifest_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                run_git(["add", "-f", "--", manifest_rel], cwd=work_dir, secrets_to_redact=secrets_to_redact)

        staged = run_git(
            ["diff", "--cached", "--name-only"],
            cwd=work_dir,
            secrets_to_redact=secrets_to_redact,
        ).stdout.strip()
        if not staged:
            write_summary(
                build_publish_summary(
                    title="Publish EPUB",
                    status_line=f"Already up to date ({len(rel_paths)} EPUB(s) unchanged; no push needed).",
                    server_url=server_url,
                    repository=repository,
                    target_branch=target_branch,
                    current_branch=current_branch,
                    source_sha=source_sha,
                    rel_paths=rel_paths,
                    manifest_rel=manifest_rel,
                )
            )
            return 0

        commit_msg = f"chore(epub): publish built EPUBs from {current_branch} ({source_sha[:8]})"
        run_git(["commit", "-m", commit_msg], cwd=work_dir, secrets_to_redact=secrets_to_redact)
        push_res = run_git(
            ["push", "origin", f"HEAD:refs/heads/{target_branch}"],
            cwd=work_dir,
            secrets_to_redact=secrets_to_redact,
            check=False,
        )
        if push_res.returncode == 0:
            write_summary(
                build_publish_summary(
                    title="Publish EPUB",
                    status_line=f"Published {len(rel_paths)} EPUB(s) to `{target_branch}` successfully.",
                    server_url=server_url,
                    repository=repository,
                    target_branch=target_branch,
                    current_branch=current_branch,
                    source_sha=source_sha,
                    rel_paths=rel_paths,
                    manifest_rel=manifest_rel,
                )
            )
            return 0

        last_err = sanitize_output((push_res.stderr or push_res.stdout).strip(), secrets_to_redact)
        print(f"Push attempt {attempt}/3 failed (will retry): {last_err}", file=sys.stderr)

    print(f"ERROR: Failed to push EPUBs to '{target_branch}' after 3 attempts:\n{last_err}", file=sys.stderr)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish built LaTeX EPUBs to a target branch.")
    parser.add_argument("--source-dir", required=True, help="Directory containing exported EPUBs")
    parser.add_argument("--target-branch", default="page", help="Target branch name")
    parser.add_argument("--export-root", default="build", help="Export root folder inside target branch")
    parser.add_argument("--allowed-branch", default="main", help="Allowed source branch (must be 'main' or 'master')")
    parser.add_argument("--current-branch", required=True, help="Current source branch name")
    parser.add_argument("--source-sha", default="HEAD", help="Source commit SHA")
    parser.add_argument("--generate-manifest", default="true", help="Generate <export-root>/<manifest-filename>")
    parser.add_argument("--manifest-filename", default="epub-manifest.json", help="Manifest JSON filename inside export-root")
    parser.add_argument("--dry-run", default="false", help="Stage without pushing")
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--server-url", default=os.environ.get("GITHUB_SERVER_URL", "https://github.com"))
    parser.add_argument("--work-dir", default=".ci-publish-epub-repo", help="Temporary git working directory")
    parser.add_argument("--remote-url-override", default="", help="Optional git remote override for testing")
    args = parser.parse_args()

    return publish_epubs(
        source_dir=Path(args.source_dir).resolve(),
        work_dir=Path(args.work_dir).resolve(),
        target_branch=args.target_branch,
        export_root=args.export_root,
        allowed_branch=args.allowed_branch,
        current_branch=args.current_branch,
        source_sha=args.source_sha,
        github_token=os.environ.get("GITHUB_TOKEN", ""),
        repository=args.repository,
        server_url=args.server_url,
        generate_manifest=parse_bool(args.generate_manifest),
        manifest_filename=args.manifest_filename,
        dry_run=parse_bool(args.dry_run),
        remote_url_override=args.remote_url_override,
    )


if __name__ == "__main__":
    sys.exit(main())
