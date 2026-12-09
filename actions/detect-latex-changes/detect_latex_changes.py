#!/usr/bin/env python3
"""Detect whether changed files require a LaTeX build and guard against personal AI folders.

Condition (strict):
  Proceed to build if any changed file either:
    (1) is a .tex file directly, OR
    (2) is located directly inside a folder that contains at least one .tex
        file (immediate directory only, ignoring subfolders).
  Otherwise, stop cleanly (should_build=false).
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ZERO_SHA = "0" * 40
DOC_CLASS_RE = re.compile(r"\\documentclass(?:\[[^\]]*\])?\{[^}]+\}")


def is_zero_sha(ref: str) -> bool:
    """Return True for all-zero SHA-1 (40 chars) or SHA-256 (64 chars) refs."""
    cleaned = ref.strip()
    return len(cleaned) in (40, 64) and set(cleaned) == {"0"}

FORBIDDEN_AI_DIRS = {
    ".agents",
    ".claude",
    ".cursor",
    ".codex",
    ".gemini",
    ".windsurf",
    ".kiro",
    ".cline",
    ".roo",
    ".continue",
    ".opencode",
    ".trae",
    ".augment",
    ".amazonq",
}


def find_forbidden_ai_paths(changed_non_deleted_files: list[str]) -> list[str]:
    """Return added/modified/renamed files located inside forbidden personal AI folders."""
    violations: list[str] = []
    for rel in changed_non_deleted_files:
        norm = Path(rel).as_posix()
        parts = Path(norm).parts
        if any(part in FORBIDDEN_AI_DIRS or part.startswith(".aider") for part in parts[:-1]) or (
            parts and (parts[0] in FORBIDDEN_AI_DIRS or parts[0].startswith(".aider"))
        ):
            violations.append(norm)
    return sorted(set(violations))


def run_git(args: list[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", f"safe.directory={cwd.resolve()}", "-c", "core.quotepath=false", *args],
        cwd=str(cwd),
        text=True,
        encoding="utf-8",
        errors="strict",
        capture_output=True,
        check=check,
    )


def commit_exists(ref: str, cwd: Path) -> bool:
    if not ref or is_zero_sha(ref):
        return False
    res = run_git(["cat-file", "-e", f"{ref}^{{commit}}"], cwd=cwd, check=False)
    return res.returncode == 0


def resolve_diff_range(
    repo_root: Path,
    event_name: str,
    before: str,
    after: str,
    base_sha: str,
    head_sha: str,
    default_branch: str,
) -> tuple[str | None, str | None, str]:
    """Return (base_ref, target_ref, description) for git diff."""
    target = head_sha or after or "HEAD"
    if not commit_exists(target, repo_root):
        target = "HEAD"

    if event_name == "pull_request":
        if commit_exists(base_sha, repo_root):
            return base_sha, target, f"PR diff ({base_sha[:8]}...{target[:8]})"
        if commit_exists(f"{target}~1", repo_root):
            return f"{target}~1", target, f"PR parent diff ({target[:8]}~1..{target[:8]})"
        return None, target, f"single commit fallback ({target[:8]})"

    if event_name == "push":
        if commit_exists(before, repo_root):
            return before, target, f"push diff ({before[:8]}..{target[:8]})"

    # New branch push, force-push with missing `before`, or workflow_dispatch auto-diff.
    for candidate in (f"origin/{default_branch}", default_branch):
        if commit_exists(candidate, repo_root):
            mb = run_git(["merge-base", candidate, target], cwd=repo_root, check=False)
            if mb.returncode == 0:
                base = mb.stdout.strip()
                target_sha = run_git(["rev-parse", target], cwd=repo_root).stdout.strip()
                if base == target_sha:
                    return None, None, f"branch matches {candidate} ({base[:8]}), no new commits"
                return base, target, f"branch diff against {candidate} ({base[:8]}..{target_sha[:8]})"

    if commit_exists(f"{target}~1", repo_root):
        return f"{target}~1", target, f"parent commit diff ({target[:8]}~1..{target[:8]})"

    return None, target, f"initial commit diff ({target[:8]})"


def get_changed_files(
    repo_root: Path,
    base: str | None,
    target: str | None,
    diff_filter: str = "ACMRD",
    three_dot: bool = False,
) -> list[str]:
    if target is None:
        return []
    if base is None:
        res = run_git(
            ["diff-tree", "--no-commit-id", "--name-only", "-r", "--root", f"--diff-filter={diff_filter}", target],
            cwd=repo_root,
        )
    else:
        sep = "..." if three_dot else ".."
        res = run_git(["diff", "--name-only", f"--diff-filter={diff_filter}", f"{base}{sep}{target}"], cwd=repo_root)
    return [line.strip() for line in res.stdout.splitlines() if line.strip()]


def folder_has_direct_tex(folder: Path) -> bool:
    """Return True iff `folder` directly contains at least one .tex file (depth 1)."""
    if not folder.is_dir():
        return False
    for entry in folder.iterdir():
        if entry.is_file() and entry.suffix.lower() == ".tex" and not entry.name.startswith("_ci_standalone_"):
            return True
    return False


def is_main_tex_file(path: Path) -> bool:
    """Return True iff `path` matches *main*.tex (e.g. main.tex, main-part2.tex) with \\documentclass."""
    if not path.is_file() or path.name.startswith("_ci_standalone_"):
        return False
    if not fnmatch.fnmatch(path.name.lower(), "*main*.tex"):
        return False
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(DOC_CLASS_RE.search(text))


def folder_main_tex_files(folder: Path) -> list[Path]:
    """Return immediate *main*.tex root files directly inside `folder` (depth 1)."""
    if not folder.is_dir():
        return []
    return sorted(
        (entry for entry in folder.iterdir() if is_main_tex_file(entry)),
        key=lambda p: p.name,
    )


def normalize_rel_dir(rel_path: str) -> str:
    parent = Path(rel_path).parent.as_posix()
    return "." if parent in ("", ".") else parent


def evaluate_changes(
    repo_root: Path,
    changed_files: list[str],
) -> tuple[list[str], list[str], list[str]]:
    """Evaluate build trigger conditions on changed files."""
    changed_tex_files: set[str] = set()
    target_folders: set[str] = set()
    matched_reasons: list[str] = []

    for rel in changed_files:
        norm = Path(rel).as_posix()
        full_path = repo_root / norm
        parent_rel = normalize_rel_dir(norm)
        parent_dir = repo_root / parent_rel

        is_tex = norm.lower().endswith(".tex")
        if is_tex:
            if full_path.is_file():
                changed_tex_files.add(norm)
                target_folders.add(parent_rel)
                matched_reasons.append(f"`{norm}` (updated `.tex` file)")
            elif folder_has_direct_tex(parent_dir):
                target_folders.add(parent_rel)
                matched_reasons.append(f"`{norm}` (deleted `.tex` in folder `{parent_rel}` with remaining `.tex` files)")
        else:
            if folder_has_direct_tex(parent_dir):
                target_folders.add(parent_rel)
                matched_reasons.append(f"`{norm}` (immediate folder `{parent_rel}` contains `.tex` files)")

    return sorted(changed_tex_files), sorted(target_folders), matched_reasons


def parse_manual_inputs(
    repo_root: Path,
    manual_folder: str,
    manual_tex_files: str,
) -> tuple[list[str], list[str], list[str]]:
    changed_tex_files: set[str] = set()
    target_folders: set[str] = set()
    reasons: list[str] = []

    if manual_tex_files.strip():
        for raw in manual_tex_files.split(","):
            item = raw.strip().replace("\\", "/")
            if not item:
                continue
            full = repo_root / item
            if not full.is_file():
                raise SystemExit(f"ERROR: Manual target_tex_files entry not found: {item}")
            if not item.lower().endswith(".tex"):
                raise SystemExit(f"ERROR: Manual target_tex_files entry is not a .tex file: {item}")
            changed_tex_files.add(item)
            parent_rel = normalize_rel_dir(item)
            target_folders.add(parent_rel)
            reasons.append(f"`{item}` (manual `workflow_dispatch` `.tex` input)")

    if manual_folder.strip():
        folder_rel = manual_folder.strip().replace("\\", "/").rstrip("/") or "."
        folder_path = repo_root / folder_rel
        if not folder_path.is_dir():
            raise SystemExit(f"ERROR: Selected build folder not found: {folder_rel}")
        main_files = folder_main_tex_files(folder_path)
        if not main_files:
            raise SystemExit(
                f"ERROR: Selected build folder `{folder_rel}` must directly contain at least one `*main*.tex` "
                f"root file (with \\documentclass), e.g. `main.tex` or `main-part2.tex`."
            )
        target_folders.add(folder_rel)
        matched_names = ", ".join(f"`{p.name}`" for p in main_files)
        reasons.append(f"`{folder_rel}` (manual `workflow_dispatch` folder; found {matched_names})")

    return sorted(changed_tex_files), sorted(target_folders), reasons


def write_github_output(outputs: dict[str, str]) -> None:
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if not gh_out:
        return
    with open(gh_out, "a", encoding="utf-8") as fh:
        for key, value in outputs.items():
            fh.write(f"{key}={value}\n")


def write_step_summary(
    diff_desc: str,
    changed_files: list[str],
    should_build: bool,
    changed_tex_files: list[str],
    target_folders: list[str],
    reasons: list[str],
) -> None:
    lines = [
        "## LaTeX Change Detection",
        "",
        f"- **Diff / Mode:** {diff_desc}",
        f"- **Changed files inspected:** {len(changed_files)}",
        f"- **Decision:** {'Proceed to build' if should_build else 'Stop (no `.tex` file or immediate `.tex` folder affected)'}",
    ]
    if reasons:
        lines.append("")
        lines.append("### Trigger matches")
        for r in reasons[:30]:
            lines.append(f"- {r}")
        if len(reasons) > 30:
            lines.append(f"- ... and {len(reasons) - 30} more")
    if changed_tex_files:
        lines.append("")
        lines.append("### Changed `.tex` files detected")
        for f in changed_tex_files:
            lines.append(f"- `{f}`")
    if target_folders:
        lines.append("")
        lines.append("### Full-folder build targets")
        for d in target_folders:
            lines.append(f"- `{d}`")

    text = "\n".join(lines) + "\n"
    print(text)

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(text)


def parse_bool(raw: str) -> bool:
    return raw.strip().lower() in ("1", "true", "yes", "on")


def main() -> int:
    parser = argparse.ArgumentParser(description="Detect LaTeX changes and enforce AI-folder hygiene.")
    parser.add_argument("--repo-root", default=".", help="Path to repository root")
    parser.add_argument("--event-name", default=os.environ.get("GITHUB_EVENT_NAME", "push"))
    parser.add_argument("--before", default="")
    parser.add_argument("--after", default=os.environ.get("GITHUB_SHA", "HEAD"))
    parser.add_argument("--base-sha", default="")
    parser.add_argument("--head-sha", default="")
    parser.add_argument("--default-branch", default="main")
    parser.add_argument("--manual-folder", default="")
    parser.add_argument("--manual-tex-files", default="")
    parser.add_argument("--block-ai-folders", default="true")
    args = parser.parse_args()

    repo_root = Path(args.repo_root).resolve()
    block_ai = parse_bool(args.block_ai_folders)

    if args.manual_folder.strip() or args.manual_tex_files.strip():
        changed_tex_files, target_folders, reasons = parse_manual_inputs(
            repo_root, args.manual_folder, args.manual_tex_files
        )
        changed_files = changed_tex_files[:]
        diff_desc = "explicit target inputs"
    else:
        base, target, diff_desc = resolve_diff_range(
            repo_root=repo_root,
            event_name=args.event_name,
            before=args.before,
            after=args.after,
            base_sha=args.base_sha,
            head_sha=args.head_sha,
            default_branch=args.default_branch,
        )
        use_three_dot = args.event_name == "pull_request" and base is not None and "..." in diff_desc
        if block_ai:
            non_deleted_files = get_changed_files(
                repo_root, base, target, diff_filter="ACMR", three_dot=use_three_dot
            )
            ai_violations = find_forbidden_ai_paths(non_deleted_files)
            if ai_violations:
                msg_lines = [
                    "## Policy Check Failed: Personal AI Folder Detected",
                    "",
                    "Personal AI folders (`.agents/`, `.claude/`, `.cursor/`, `.codex/`, `.gemini/`, etc.) must not be pushed to GitHub.",
                    "",
                    "### Blocked file(s)",
                    *[f"- `{p}`" for p in ai_violations],
                    "",
                    "Run `git rm -r --cached <folder>` to untrack while keeping your local copy.",
                ]
                msg = "\n".join(msg_lines) + "\n"
                print(msg, file=sys.stderr)
                summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
                if summary_file:
                    with open(summary_file, "a", encoding="utf-8") as fh:
                        fh.write(msg)
                return 1

        changed_files = get_changed_files(repo_root, base, target, diff_filter="ACMRD", three_dot=use_three_dot)
        changed_tex_files, target_folders, reasons = evaluate_changes(repo_root, changed_files)

    should_build = bool(target_folders)
    write_github_output(
        {
            "should_build": "true" if should_build else "false",
            "changed_tex_files": json.dumps(changed_tex_files, ensure_ascii=True),
            "target_folders": json.dumps(target_folders, ensure_ascii=True),
        }
    )
    write_step_summary(
        diff_desc=diff_desc,
        changed_files=changed_files,
        should_build=should_build,
        changed_tex_files=changed_tex_files,
        target_folders=target_folders,
        reasons=reasons,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
