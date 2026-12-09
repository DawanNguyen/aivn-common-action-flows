#!/usr/bin/env python3
"""Build LaTeX files standalone, build full folders, enforce strict diagnostics, and clean up."""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

WRAPPER_BASENAME = "_ci_standalone_wrapper"
WRAPPER_FILENAME = f"{WRAPPER_BASENAME}.tex"
ARTIFACTS_DIR_NAME = ".ci-artifacts"
EXPORT_STAGING_SUBDIR = "pdfs"
EXPORT_LAYOUTS = ("branch", "mirror", "flat")

DOC_CLASS_RE = re.compile(r"\\documentclass(?:\[[^\]]*\])?\{[^}]+\}")
BEGIN_DOC_RE = re.compile(r"\\begin\{document\}")
INPUT_RE = re.compile(r"\\(?:input|include)\{([^}]+)\}")

LOG_WARNING_START_RE = re.compile(
    r"^(?:LaTeX|LaTeX Font|Package [^\s:]+|Class [^\s:]+|pdfTeX)\s+Warning:"
)
LOG_CONTINUATION_RE = re.compile(r"^(?:\([A-Za-z0-9_.-]+\)\s{2,}|\s{4,})\S")
LOG_ERROR_RE = re.compile(r"^(?:!|Missing character:|Runaway argument\?|LaTeX Error:)")
BLG_DIAG_RE = re.compile(r"\b(WARN|ERROR)\s*-\s*(.+)$")


@dataclass
class BuildResult:
    step: str
    target: str
    mode: str
    ok: bool
    message: str = ""
    log_copy: str = ""
    output_pdf: str = ""
    diagnostics: list[str] = field(default_factory=list)


def parse_bool(raw: str) -> bool:
    return raw.strip().lower() in ("1", "true", "yes", "on")


def sanitize_path_token(raw: str) -> str:
    """Convert a branch name or relative folder path into a safe single path token."""
    cleaned = raw.strip().replace("\\", "/").strip("/")
    if not cleaned or cleaned == ".":
        return "root"
    cleaned = cleaned.replace("/", "_")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", cleaned)
    return cleaned.strip("_") or "root"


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
            raise ValueError(f"Path traversal ('..') is not allowed in export path: {raw}")
        safe_seg = re.sub(r"[^A-Za-z0-9._-]+", "_", seg).strip("_")
        if safe_seg:
            parts.append(safe_seg)
    return parts


def strip_tex_comments(text: str) -> str:
    cleaned_lines: list[str] = []
    for line in text.splitlines():
        out: list[str] = []
        escaped = False
        for ch in line:
            if escaped:
                out.append(ch)
                escaped = False
            elif ch == "\\":
                out.append(ch)
                escaped = True
            elif ch == "%":
                break
            else:
                out.append(ch)
        cleaned_lines.append("".join(out))
    return "\n".join(cleaned_lines)


def is_root_tex(tex_path: Path) -> bool:
    try:
        content = tex_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(DOC_CLASS_RE.search(strip_tex_comments(content)))


def is_main_tex(tex_path: Path) -> bool:
    return fnmatch.fnmatch(tex_path.name.lower(), "*main*.tex") and is_root_tex(tex_path)


def discover_root_tex_files(folder: Path) -> list[Path]:
    roots: list[Path] = []
    if not folder.is_dir():
        return roots
    for entry in sorted(folder.iterdir(), key=lambda p: p.name):
        if (
            entry.is_file()
            and entry.suffix.lower() == ".tex"
            and not entry.name.startswith(WRAPPER_BASENAME)
            and is_root_tex(entry)
        ):
            roots.append(entry)
    return roots


def extract_preamble(root_tex: Path) -> str | None:
    content = root_tex.read_text(encoding="utf-8", errors="replace")
    match = BEGIN_DOC_RE.search(content)
    if not match:
        return None
    return content[: match.start()].rstrip() + "\n"


def find_parent_preamble(frag_path: Path) -> tuple[str, str]:
    """Find the best preamble for compiling a chapter fragment standalone."""
    folder = frag_path.parent
    roots = discover_root_tex_files(folder)
    target_names = {frag_path.stem, frag_path.name}

    for root in roots:
        content = strip_tex_comments(root.read_text(encoding="utf-8", errors="replace"))
        for match in INPUT_RE.finditer(content):
            ref = match.group(1).strip().strip('"')
            if ref in target_names or Path(ref).stem == frag_path.stem:
                preamble = extract_preamble(root)
                if preamble:
                    return preamble, f"preamble from {root.name}"

    preferred = [r for r in roots if r.name == "main.tex"] + roots
    for root in preferred:
        preamble = extract_preamble(root)
        if preamble:
            return preamble, f"fallback preamble from {root.name}"

    lines = ["\\documentclass{article}"]
    if (folder / "references.bib").is_file():
        lines.append("\\addbibresource{references.bib}")
    return "\n".join(lines) + "\n", "minimal article preamble"


def build_tex_env(repo_root: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("LC_ALL", "C.UTF-8")
    env.setdefault("LANG", "C.UTF-8")
    shared_latex = repo_root / "shared" / "latex"
    if shared_latex.is_dir():
        sep = os.pathsep
        existing = env.get("TEXINPUTS", "")
        env["TEXINPUTS"] = f"{shared_latex.as_posix()}//{sep}{existing}{sep}"
    return env


def locate_output_file(
    repo_root: Path,
    expected_out_dirs: list[Path],
    filename: str,
) -> Path | None:
    for candidate_dir in expected_out_dirs:
        candidate = candidate_dir / filename
        if candidate.is_file():
            return candidate
    build_root = repo_root / "build"
    if build_root.is_dir():
        matches = [p for p in build_root.rglob(filename) if p.is_file()]
        if matches:
            return max(matches, key=lambda p: p.stat().st_mtime)
    return None


def collect_build_diagnostics(log_path: Path | None, blg_path: Path | None) -> list[str]:
    """Extract remaining warnings and errors from final .log and .blg files."""
    findings: list[str] = []

    if log_path and log_path.is_file():
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        i = 0
        while i < len(lines):
            line = lines[i]
            if LOG_WARNING_START_RE.match(line):
                parts = [line.strip()]
                j = i + 1
                while j < len(lines) and LOG_CONTINUATION_RE.match(lines[j]):
                    cont = re.sub(r"^\([A-Za-z0-9_.-]+\)\s+", "", lines[j]).strip()
                    if cont:
                        parts.append(cont)
                    j += 1
                findings.append(" ".join(parts))
                i = j
                continue
            if LOG_ERROR_RE.match(line):
                findings.append(line.strip())
            i += 1

    if blg_path and blg_path.is_file():
        for line in blg_path.read_text(encoding="utf-8", errors="replace").splitlines():
            match = BLG_DIAG_RE.search(line)
            if match:
                level, detail = match.group(1), match.group(2).strip()
                findings.append(f"[Biber {level}] {detail}")

    deduped: list[str] = []
    seen: set[str] = set()
    for item in findings:
        if item not in seen:
            seen.add(item)
            deduped.append(item)
    return deduped


def emit_ci_annotations(target: str, diagnostics: list[str], level: str = "error") -> None:
    for msg in diagnostics[:15]:
        safe = msg.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::{level} title=LaTeX build diagnostic ({target})::{safe}", flush=True)


def run_latexmk(
    repo_root: Path,
    tex_file: Path,
    fallback_out_dir: Path,
    force_rebuild: bool = True,
    strict_warnings: bool = True,
) -> tuple[bool, str, Path | None, Path | None, Path | None, list[str]]:
    """Compile a single root .tex file using topic .latexmkrc when available."""
    folder = tex_file.parent
    latexmkrc = folder / ".latexmkrc"
    env = build_tex_env(repo_root)

    (repo_root / "build").mkdir(parents=True, exist_ok=True)
    fallback_out_dir.mkdir(parents=True, exist_ok=True)

    if latexmkrc.is_file():
        cmd = ["latexmk", "-norc", "-r", str(latexmkrc), "-cd"]
        if force_rebuild:
            cmd.append("-g")
        cmd.append(str(tex_file))
        expected_out_dirs = [repo_root / "build" / folder.parent.name, repo_root / "build", folder]
    else:
        cmd = [
            "latexmk",
            "-pdf",
            "-interaction=nonstopmode",
            "-halt-on-error",
            "-file-line-error",
            f"-outdir={fallback_out_dir}",
            "-cd",
        ]
        if force_rebuild:
            cmd.append("-g")
        cmd.append(str(tex_file))
        expected_out_dirs = [fallback_out_dir, folder]

    print(f"  Running: {' '.join(cmd)}", flush=True)
    proc = subprocess.run(
        cmd,
        cwd=str(repo_root),
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )

    log_path = locate_output_file(repo_root, expected_out_dirs, f"{tex_file.stem}.log")
    blg_path = locate_output_file(repo_root, expected_out_dirs, f"{tex_file.stem}.blg")
    pdf_path = locate_output_file(repo_root, expected_out_dirs, f"{tex_file.stem}.pdf")
    diagnostics = collect_build_diagnostics(log_path, blg_path)

    if proc.returncode == 0 and not diagnostics:
        return True, "OK", log_path, blg_path, pdf_path, []

    if proc.returncode == 0 and diagnostics:
        if strict_warnings:
            print(
                f"  Build failed strict check: {len(diagnostics)} warning(s)/error(s) detected:",
                file=sys.stderr,
                flush=True,
            )
            for d in diagnostics:
                print(f"    - {d}", file=sys.stderr, flush=True)
            emit_ci_annotations(tex_file.name, diagnostics, level="error")
            return (
                False,
                f"Failed: {len(diagnostics)} warning(s)/error(s) in build log",
                log_path,
                blg_path,
                pdf_path,
                diagnostics,
            )
        emit_ci_annotations(tex_file.name, diagnostics, level="warning")
        return True, f"OK ({len(diagnostics)} warning(s))", log_path, blg_path, pdf_path, diagnostics

    error_lines: list[str] = []
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    for line in combined.splitlines():
        if line.startswith("!") or ": error:" in line.lower() or "LaTeX Error:" in line or "Latexmk:" in line:
            error_lines.append(line)
    excerpt = "\n".join(error_lines[-15:]) if error_lines else "\n".join(combined.splitlines()[-25:])
    print(excerpt, file=sys.stderr, flush=True)
    if diagnostics:
        emit_ci_annotations(tex_file.name, diagnostics, level="error")
    return False, f"latexmk exited with code {proc.returncode}", log_path, blg_path, pdf_path, diagnostics


def export_built_pdf(
    repo_root: Path,
    pdf_path: Path | None,
    export_root: str,
    branch_name: str,
    rel_folder: str,
    tex_stem: str,
    export_layout: str = "branch",
) -> str:
    """Copy a compiled PDF to <export_root>/... using the chosen layout and stage for upload."""
    if not pdf_path or not pdf_path.is_file():
        return ""
    layout = (export_layout or "branch").strip().lower()
    if layout not in EXPORT_LAYOUTS:
        raise ValueError(
            f"Unsupported export layout '{export_layout}'. Expected one of: {', '.join(EXPORT_LAYOUTS)}"
        )

    root_parts = sanitize_rel_parts(export_root) or ["build"]
    root_rel = Path(*root_parts)

    if layout == "branch":
        safe_branch = sanitize_path_token(branch_name)
        safe_folder = sanitize_path_token(rel_folder)
        rel_export = root_rel / safe_branch / f"{safe_folder}@{tex_stem}.pdf"
    elif layout == "flat":
        safe_folder = sanitize_path_token(rel_folder)
        rel_export = root_rel / f"{safe_folder}@{tex_stem}.pdf"
    else:  # mirror
        folder_parts = sanitize_rel_parts(rel_folder)
        rel_export = root_rel.joinpath(*folder_parts, f"{tex_stem}.pdf")

    workspace_dest = repo_root / rel_export
    workspace_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(pdf_path, workspace_dest)

    staging_dest = repo_root / ARTIFACTS_DIR_NAME / EXPORT_STAGING_SUBDIR / rel_export
    staging_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(pdf_path, staging_dest)

    return rel_export.as_posix()


def save_failure_log(
    repo_root: Path, log_path: Path | None, blg_path: Path | None, label: str
) -> str:
    logs_dir = repo_root / ARTIFACTS_DIR_NAME / "logs"
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", label).strip("_")[:120]
    saved: list[str] = []
    if log_path and log_path.is_file():
        logs_dir.mkdir(parents=True, exist_ok=True)
        dest = logs_dir / f"{safe_name}.log"
        shutil.copy2(log_path, dest)
        saved.append(dest.relative_to(repo_root).as_posix())
    if blg_path and blg_path.is_file():
        logs_dir.mkdir(parents=True, exist_ok=True)
        dest = logs_dir / f"{safe_name}.blg"
        shutil.copy2(blg_path, dest)
        saved.append(dest.relative_to(repo_root).as_posix())
    return ", ".join(saved)


def cleanup_wrapper_artifacts(repo_root: Path, folder: Path) -> None:
    for p in folder.glob(f"{WRAPPER_BASENAME}*"):
        if p.is_file():
            p.unlink(missing_ok=True)
    build_root = repo_root / "build"
    if build_root.is_dir():
        for p in build_root.rglob(f"{WRAPPER_BASENAME}*"):
            if p.is_file():
                p.unlink(missing_ok=True)


def run_step2_standalone(
    repo_root: Path, changed_tex_files: list[str], strict_warnings: bool = True
) -> list[BuildResult]:
    results: list[BuildResult] = []
    if not changed_tex_files:
        print("=== No .tex files directly updated — skipping standalone builds. ===")
        return results

    print(f"=== Building {len(changed_tex_files)} updated .tex file(s) standalone ===")
    fallback_out = repo_root / "build" / "ci-standalone"

    for rel in changed_tex_files:
        tex_path = repo_root / rel
        if not tex_path.is_file():
            results.append(BuildResult("Standalone", rel, "missing", False, "File does not exist"))
            continue

        if is_root_tex(tex_path):
            print(f"[Standalone] Direct build: {rel}")
            ok, msg, log_path, blg_path, _, diags = run_latexmk(
                repo_root, tex_path, fallback_out, strict_warnings=strict_warnings
            )
            log_copy = "" if ok else save_failure_log(repo_root, log_path, blg_path, f"standalone_{rel}")
            results.append(BuildResult("Standalone", rel, "direct root", ok, msg, log_copy, diagnostics=diags))
        else:
            preamble, preamble_src = find_parent_preamble(tex_path)
            wrapper_path = tex_path.parent / WRAPPER_FILENAME
            print(f"[Standalone] Wrapped build: {rel} ({preamble_src})")
            wrapper_content = (
                f"{preamble}\n"
                "\\begin{document}\n"
                f"\\input{{{tex_path.stem}}}\n"
                "\\end{document}\n"
            )
            try:
                wrapper_path.write_text(wrapper_content, encoding="utf-8")
                ok, msg, log_path, blg_path, _, diags = run_latexmk(
                    repo_root, wrapper_path, fallback_out, strict_warnings=strict_warnings
                )
                log_copy = "" if ok else save_failure_log(repo_root, log_path, blg_path, f"standalone_{rel}")
                results.append(
                    BuildResult("Standalone", rel, f"wrapped ({preamble_src})", ok, msg, log_copy, diagnostics=diags)
                )
            finally:
                cleanup_wrapper_artifacts(repo_root, tex_path.parent)

    return results


def run_step3_folders(
    repo_root: Path,
    target_folders: list[str],
    branch_name: str,
    export_root: str = "build",
    export_layout: str = "branch",
    strict_warnings: bool = True,
) -> list[BuildResult]:
    results: list[BuildResult] = []
    print(f"=== Building whole folder(s): {', '.join(target_folders)} ===")

    build_dir = repo_root / "build"
    if build_dir.is_dir():
        shutil.rmtree(build_dir, ignore_errors=True)
    export_staging = repo_root / ARTIFACTS_DIR_NAME / EXPORT_STAGING_SUBDIR
    if export_staging.is_dir():
        shutil.rmtree(export_staging, ignore_errors=True)

    fallback_out = repo_root / "build" / "ci-folder"

    for rel_folder in target_folders:
        folder = (repo_root / rel_folder).resolve()
        all_roots = discover_root_tex_files(folder)
        main_roots = [p for p in all_roots if is_main_tex(p)]
        roots = main_roots if main_roots else all_roots
        if not roots:
            msg = f"No root .tex file (containing \\documentclass) found directly in `{rel_folder}`"
            print(f"[Folder] WARNING: {msg}")
            results.append(BuildResult("Folder", rel_folder, "no root .tex", False, msg))
            continue

        for root_tex in roots:
            rel_root = root_tex.relative_to(repo_root).as_posix()
            print(f"[Folder] Full-folder build: {rel_root}")
            ok, msg, log_path, blg_path, pdf_path, diags = run_latexmk(
                repo_root, root_tex, fallback_out, strict_warnings=strict_warnings
            )
            log_copy = "" if ok else save_failure_log(repo_root, log_path, blg_path, f"folder_{rel_root}")
            output_pdf = (
                export_built_pdf(
                    repo_root,
                    pdf_path,
                    export_root,
                    branch_name,
                    rel_folder,
                    root_tex.stem,
                    export_layout=export_layout,
                )
                if ok
                else ""
            )
            if output_pdf:
                print(f"  Exported PDF: {output_pdf}")
            results.append(
                BuildResult("Folder", rel_root, "folder root", ok, msg, log_copy, output_pdf, diagnostics=diags)
            )

    return results


def run_step4_cleanup(repo_root: Path) -> int:
    print("=== Cleaning up build and temporary files ===")
    for rel_dir in ("build", ARTIFACTS_DIR_NAME):
        target = repo_root / rel_dir
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
            print(f"  Removed: {rel_dir}/")

    removed_wrappers = 0
    for wrapper in repo_root.rglob(f"{WRAPPER_BASENAME}*"):
        if wrapper.is_file():
            wrapper.unlink(missing_ok=True)
            removed_wrappers += 1
    if removed_wrappers:
        print(f"  Removed {removed_wrappers} temporary wrapper file(s)")

    status = subprocess.run(
        ["git", "-c", f"safe.directory={repo_root.resolve()}", "-c", "core.quotepath=false", "status", "--short"],
        cwd=str(repo_root),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if status.returncode == 0:
        if status.stdout.strip():
            print("  Remaining git status entries:")
            print(status.stdout.rstrip())
        else:
            print("  Working tree is clean.")
    return 0


def append_summary(title: str, results: list[BuildResult]) -> None:
    lines = [f"## {title}", ""]
    if not results:
        lines.append("_Skipped (no targets)._")
    else:
        lines.extend(
            [
                "| Target | Mode | Status | Details |",
                "| :--- | :--- | :---: | :--- |",
            ]
        )
        for r in results:
            badge = "PASS" if r.ok else "FAIL"
            detail = r.message
            if r.output_pdf:
                detail += f" -> `{r.output_pdf}`"
            if r.log_copy:
                detail += f" (logs: `{r.log_copy}`)"
            lines.append(f"| `{r.target}` | {r.mode} | **{badge}** | {detail} |")

        for r in results:
            if r.diagnostics:
                lines.extend(["", f"### Warnings / Errors in `{r.target}` ({len(r.diagnostics)})", ""])
                for item in r.diagnostics[:25]:
                    lines.append(f"- `{item}`")
                if len(r.diagnostics) > 25:
                    lines.append(f"- ... and {len(r.diagnostics) - 25} more (see uploaded failure logs)")

    text = "\n".join(lines) + "\n\n"
    print(text)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(description="LaTeX CI build & cleanup helper.")
    parser.add_argument("--repo-root", default=".", help="Path to repository root")
    sub = parser.add_subparsers(dest="command", required=True)

    p_step2 = sub.add_parser("step2", help="Run standalone builds for updated .tex files")
    p_step2.add_argument("--changed-tex-json", required=True, help="JSON list of changed .tex paths")
    p_step2.add_argument("--strict-warnings", default="true", help="Fail on any warning/error")

    p_step3 = sub.add_parser("step3", help="Run full-folder builds")
    p_step3.add_argument("--target-folders-json", required=True, help="JSON list of target folders")
    p_step3.add_argument("--branch-name", default="local", help="Branch name for exported PDF path")
    p_step3.add_argument("--export-root", default="build", help="Root folder name for exported PDFs")
    p_step3.add_argument(
        "--export-layout",
        default="branch",
        choices=EXPORT_LAYOUTS,
        help="Path layout for exported PDFs (branch, mirror, or flat)",
    )
    p_step3.add_argument("--strict-warnings", default="true", help="Fail on any warning/error")

    sub.add_parser("cleanup", help="Clean up build and temporary files")

    args = parser.parse_args()
    repo_root = Path(args.repo_root).resolve()

    if args.command == "step2":
        changed_tex_files = json.loads(args.changed_tex_json)
        results = run_step2_standalone(
            repo_root, changed_tex_files, strict_warnings=parse_bool(args.strict_warnings)
        )
        append_summary("Standalone `.tex` Builds", results)
        return 0 if all(r.ok for r in results) else 1

    if args.command == "step3":
        target_folders = json.loads(args.target_folders_json)
        results = run_step3_folders(
            repo_root,
            target_folders,
            branch_name=args.branch_name,
            export_root=args.export_root,
            export_layout=args.export_layout,
            strict_warnings=parse_bool(args.strict_warnings),
        )
        append_summary("Full-Folder LaTeX Builds", results)
        return 0 if all(r.ok for r in results) else 1

    if args.command == "cleanup":
        return run_step4_cleanup(repo_root)

    return 2


if __name__ == "__main__":
    sys.exit(main())
