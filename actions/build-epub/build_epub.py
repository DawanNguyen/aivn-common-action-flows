#!/usr/bin/env python3
"""Convert modular LaTeX project folders into theme-neutral EPUB3 archives."""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

WRAPPER_BASENAME = "_ci_standalone_wrapper"
ARTIFACTS_DIR_NAME = ".ci-artifacts"
EXPORT_STAGING_SUBDIR = "epubs"
WORK_SUBDIR = "epub-work"
EXPORT_LAYOUTS = ("branch", "mirror", "flat")
MATH_MODES = ("mathml", "webtex", "plain")

DOC_CLASS_RE = re.compile(r"\\documentclass(?:\[[^\]]*\])?\{([^}]+)\}")
INPUT_RE = re.compile(r"\\(?:input|include)\{([^}]+)\}")
ADDBIB_RE = re.compile(r"\\addbibresource(?:\[[^\]]*\])?\{([^}]+)\}")
INCLUDEGRAPHICS_RE = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}")
VIETNAMESE_CHARS_RE = re.compile(r"[ăâđêôơưĂÂĐÊÔƠƯáàảãạấầẩẫậắằẳẵặéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ]")

# Custom AIVN tcolorbox callouts: (env_name, takes_optional_arg, takes_title_arg, label_prefix)
CALLOUT_ENVS: tuple[tuple[str, bool, bool, str], ...] = (
    ("morong", False, True, ""),
    ("vidu", False, True, "Ví dụ"),
    ("infobox", False, True, ""),
    ("tipbox", True, True, "Tip"),
    ("notebox", True, True, "Note"),
    ("guidelinebox", True, True, "Guideline"),
    ("bluebox", True, True, ""),
    ("questionbox", True, False, "Question"),
    ("minisummaryboxaivn", False, False, "Summary"),
)


@dataclass
class EpubBuildResult:
    target: str
    ok: bool
    message: str = ""
    output_epub: str = ""
    chapter_count: int = 0
    size_bytes: int = 0
    warnings: list[str] = field(default_factory=list)


def parse_bool(raw: str) -> bool:
    return raw.strip().lower() in ("1", "true", "yes", "on")


def remove_tree(path: Path) -> None:
    if not path.exists():
        return

    def _handle_readonly(func, target, _exc):
        os.chmod(target, stat.S_IWRITE)
        func(target)

    shutil.rmtree(path, onerror=_handle_readonly)


def sanitize_path_token(raw: str) -> str:
    cleaned = raw.strip().replace("\\", "/").strip("/")
    if not cleaned or cleaned == ".":
        return "root"
    cleaned = cleaned.replace("/", "_")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", cleaned)
    return cleaned.strip("_") or "root"


def sanitize_rel_parts(raw: str) -> list[str]:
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


def extract_braced_arg(text: str, start_idx: int) -> tuple[str, int] | None:
    """Parse a balanced `{...}` group starting at `start_idx` (after optional whitespace)."""
    n = len(text)
    i = start_idx
    while i < n and text[i] in " \t\r\n":
        i += 1
    if i >= n or text[i] != "{":
        return None
    depth = 0
    buf: list[str] = []
    i += 1
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            buf.append(ch)
            buf.append(text[i + 1])
            i += 2
            continue
        if ch == "{":
            depth += 1
            buf.append(ch)
        elif ch == "}":
            if depth == 0:
                return "".join(buf), i + 1
            depth -= 1
            buf.append(ch)
        else:
            buf.append(ch)
        i += 1
    return None


def skip_optional_bracket_arg(text: str, start_idx: int) -> int:
    n = len(text)
    i = start_idx
    while i < n and text[i] in " \t\r\n":
        i += 1
    if i >= n or text[i] != "[":
        return start_idx
    depth = 0
    i += 1
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            if depth == 0:
                return i + 1
            depth -= 1
        i += 1
    return start_idx


def remove_command_with_args(text: str, command: str, num_braced_args: int = 1, optional_before: bool = False) -> str:
    """Remove all occurrences of `\\<command>` and its balanced arguments."""
    pattern = re.compile(rf"\\{re.escape(command)}(?![A-Za-z@])")
    out: list[str] = []
    pos = 0
    while True:
        match = pattern.search(text, pos)
        if not match:
            out.append(text[pos:])
            break
        out.append(text[pos : match.start()])
        cursor = match.end()
        if optional_before:
            cursor = skip_optional_bracket_arg(text, cursor)
        for _ in range(num_braced_args):
            cursor = skip_optional_bracket_arg(text, cursor)
            parsed = extract_braced_arg(text, cursor)
            if not parsed:
                break
            cursor = parsed[1]
        pos = cursor
    return "".join(out)


def clean_tex_metadata_value(raw: str) -> str:
    cleaned = raw.replace("\\\\", " — ").replace("\\&", "&").replace("~", " ")
    cleaned = re.sub(r"\s*\\and\b\s*", ", ", cleaned)
    cleaned = re.sub(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])?", "", cleaned)
    cleaned = cleaned.replace("{", "").replace("}", "")
    cleaned = re.sub(r"\s*,\s*", ", ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def extract_latex_metadata(tex_text: str, fallback_title: str) -> dict[str, str]:
    stripped = strip_tex_comments(tex_text)
    meta = {
        "title": fallback_title,
        "author": "",
        "subtitle": "",
        "lang": "vi" if VIETNAMESE_CHARS_RE.search(stripped) else "en",
    }
    for key, cmd in (("title", "title"), ("author", "author"), ("subtitle", "AIVNSetTutorialCourse")):
        match = re.search(rf"\\{cmd}(?![A-Za-z@])", stripped)
        if match:
            parsed = extract_braced_arg(stripped, match.end())
            if parsed:
                val = clean_tex_metadata_value(parsed[0])
                if val:
                    meta[key] = val
    return meta


def expand_tex_inputs(tex_path: Path, seen: set[Path] | None = None) -> str:
    """Recursively inline `\\input{...}` and `\\include{...}` directives relative to `tex_path.parent`."""
    resolved = tex_path.resolve()
    active = set(seen or ())
    if resolved in active:
        return ""
    active.add(resolved)

    raw = tex_path.read_text(encoding="utf-8", errors="replace")
    lines_out: list[str] = []
    for line in raw.splitlines():
        code_part = strip_tex_comments(line)
        match = INPUT_RE.search(code_part)
        if match:
            ref = match.group(1).strip().strip('"')
            candidates = [tex_path.parent / ref]
            if not ref.lower().endswith(".tex"):
                candidates.append(tex_path.parent / f"{ref}.tex")
            target = next((c for c in candidates if c.is_file()), None)
            if target is not None:
                prefix = code_part[: match.start()]
                suffix = code_part[match.end() :]
                if prefix.strip():
                    lines_out.append(prefix)
                lines_out.append(expand_tex_inputs(target, active))
                if suffix.strip():
                    lines_out.append(suffix)
                continue
        lines_out.append(line)
    return "\n".join(lines_out) + "\n"


def convert_callout_environments(text: str) -> str:
    """Convert custom AIVN tcolorbox environments into Pandoc-friendly `quote` blocks."""
    result = text
    for env_name, has_opt, has_title, label_prefix in CALLOUT_ENVS:
        counter = 0
        begin_re = re.compile(rf"\\begin\{{{re.escape(env_name)}\}}")
        end_re = re.compile(rf"\\end\{{{re.escape(env_name)}\}}")

        out: list[str] = []
        pos = 0
        while True:
            match = begin_re.search(result, pos)
            if not match:
                out.append(result[pos:])
                break
            out.append(result[pos : match.start()])
            cursor = match.end()
            if has_opt:
                cursor = skip_optional_bracket_arg(result, cursor)
            title_val = ""
            if has_title:
                parsed = extract_braced_arg(result, cursor)
                if parsed:
                    title_val, cursor = parsed
            counter += 1
            heading = ""
            if label_prefix and title_val:
                heading = f"{label_prefix} {counter}: {title_val}" if env_name == "vidu" else f"{label_prefix}: {title_val}"
            elif title_val:
                heading = title_val
            elif label_prefix:
                heading = label_prefix

            if heading:
                out.append(f"\\begin{{quote}}\n\\textbf{{{heading}}}\\par\n")
            else:
                out.append("\\begin{quote}\n")
            pos = cursor
        result = "".join(out)
        result = end_re.sub(r"\\end{quote}", result)
    return result


def normalize_tabularx(text: str) -> str:
    """Convert `\\begin{tabularx}{width}{cols}` into standard `\\begin{tabular}{cols}` for Pandoc."""
    begin_re = re.compile(r"\\begin\{tabularx\}")
    out: list[str] = []
    pos = 0
    while True:
        match = begin_re.search(text, pos)
        if not match:
            out.append(text[pos:])
            break
        out.append(text[pos : match.start()])
        cursor = match.end()
        width_arg = extract_braced_arg(text, cursor)
        if not width_arg:
            out.append(match.group(0))
            pos = cursor
            continue
        cols_arg = extract_braced_arg(text, width_arg[1])
        if not cols_arg:
            out.append(match.group(0))
            pos = cursor
            continue
        cols_spec = re.sub(r">\s*\{[^}]*\}", "", cols_arg[0])
        cols_spec = re.sub(r"[XY]", "l", cols_spec)
        out.append(f"\\begin{{tabular}}{{{cols_spec}}}")
        pos = cols_arg[1]
    normalized = "".join(out)
    return normalized.replace("\\end{tabularx}", "\\end{tabular}")


def resolve_graphics_paths(
    text: str,
    folder: Path,
    repo_root: Path,
    media_dir: Path,
) -> str:
    """Resolve `\\includegraphics` paths against project folder and `shared/latex/` (converting PDF figures if possible)."""
    shared_latex = repo_root / "shared" / "latex"
    search_roots = [folder]
    if shared_latex.is_dir():
        search_roots.append(shared_latex)

    def _find_image(raw_ref: str) -> Path | None:
        cleaned = raw_ref.strip().strip('"')
        exts = ("", ".png", ".jpg", ".jpeg", ".svg", ".webp", ".pdf")
        for root in search_roots:
            for ext in exts:
                candidate = root / f"{cleaned}{ext}"
                if candidate.is_file():
                    return candidate
        return None

    def _replace(match: re.Match[str]) -> str:
        raw_ref = match.group(1)
        found = _find_image(raw_ref)
        if not found:
            return match.group(0)

        target_img = found
        if found.suffix.lower() == ".pdf" and shutil.which("pdftoppm"):
            media_dir.mkdir(parents=True, exist_ok=True)
            stem_out = media_dir / sanitize_path_token(found.stem)
            proc = subprocess.run(
                ["pdftoppm", "-png", "-singlefile", "-r", "180", str(found), str(stem_out)],
                capture_output=True,
                text=True,
            )
            png_out = Path(f"{stem_out}.png")
            if proc.returncode == 0 and png_out.is_file():
                target_img = png_out

        return f"\\includegraphics{{{target_img.resolve().as_posix()}}}"

    return INCLUDEGRAPHICS_RE.sub(_replace, text)


def preprocess_latex_for_epub(
    tex_file: Path,
    repo_root: Path,
    media_dir: Path,
) -> tuple[str, dict[str, str], list[Path]]:
    """Expand inputs and normalize custom AIVN LaTeX macros/environments for clean Pandoc EPUB3 conversion."""
    expanded = expand_tex_inputs(tex_file)
    folder = tex_file.parent
    fallback_title = folder.name.replace("-", " ").replace("_", " ").strip() or tex_file.stem
    metadata = extract_latex_metadata(expanded, fallback_title=fallback_title)

    # Discover bibliography files from \addbibresource or immediate folder *.bib
    bib_files: list[Path] = []
    seen_bibs: set[Path] = set()
    for match in ADDBIB_RE.finditer(strip_tex_comments(expanded)):
        ref = match.group(1).strip().strip('"')
        candidate = folder / ref
        if candidate.is_file() and candidate.resolve() not in seen_bibs:
            seen_bibs.add(candidate.resolve())
            bib_files.append(candidate)
    for bib in sorted(folder.glob("*.bib"), key=lambda p: p.name):
        if bib.resolve() not in seen_bibs:
            seen_bibs.add(bib.resolve())
            bib_files.append(bib)

    cleaned = DOC_CLASS_RE.sub(r"\\documentclass{article}", expanded, count=1)

    # Remove custom preamble definitions & print-only macros that Pandoc cannot execute
    cleaned = remove_command_with_args(cleaned, "newtcolorbox", num_braced_args=2, optional_before=True)
    cleaned = remove_command_with_args(cleaned, "lstset", num_braced_args=1)
    cleaned = remove_command_with_args(cleaned, "AIVNSetTutorialCourse", num_braced_args=1)
    cleaned = remove_command_with_args(cleaned, "AIVNSetLogo", num_braced_args=1)
    cleaned = remove_command_with_args(cleaned, "graphicspath", num_braced_args=1)
    cleaned = remove_command_with_args(cleaned, "addbibresource", num_braced_args=1, optional_before=True)
    cleaned = remove_command_with_args(cleaned, "thispagestyle", num_braced_args=1)
    cleaned = remove_command_with_args(cleaned, "addcontentsline", num_braced_args=3)
    cleaned = remove_command_with_args(cleaned, "setcounter", num_braced_args=2)
    cleaned = remove_command_with_args(cleaned, "setlength", num_braced_args=2)
    cleaned = remove_command_with_args(cleaned, "printbibliography", num_braced_args=0, optional_before=True)

    # Remove macro definitions for LessonContents / LessonReferences / qhead if declared in preamble
    for helper_macro in ("LessonContents", "LessonReferences", "qhead"):
        cleaned = re.sub(
            rf"\\newcommand\{{\\{helper_macro}\}}(?:\[\d+\])?\{{",
            lambda m: f"\\__drop_{helper_macro}{{",
            cleaned,
        )
        cleaned = remove_command_with_args(cleaned, f"__drop_{helper_macro}", num_braced_args=1)

    for cmd in (
        "AIVNTutorialMakeTitle",
        "LessonContents",
        "LessonReferences",
        "clearpage",
        "cleardoublepage",
        "newpage",
        "phantomsection",
        "tableofcontents",
    ):
        cleaned = re.sub(rf"\\{cmd}(?![A-Za-z@])", "", cleaned)

    cleaned = re.sub(r"\\qhead\{", r"\\subsubsection*{", cleaned)
    cleaned = re.sub(r"\\cmdmono(?![A-Za-z@])", r"\\ttfamily", cleaned)
    cleaned = convert_callout_environments(cleaned)
    cleaned = normalize_tabularx(cleaned)

    # Normalize lstlisting options so Pandoc preserves Python syntax highlighting
    cleaned = re.sub(r"\\begin\{lstlisting\}(?:\[[^\]]*\])?", r"\\begin{lstlisting}[language=Python]", cleaned)

    cleaned = resolve_graphics_paths(cleaned, folder=folder, repo_root=repo_root, media_dir=media_dir)
    return cleaned, metadata, bib_files


def validate_epub_archive(epub_path: Path) -> tuple[bool, str, int]:
    """Verify an EPUB3 file is a valid ZIP archive with mimetype, container.xml, OPF, and XHTML chapters."""
    if not epub_path.is_file() or epub_path.stat().st_size == 0:
        return False, "Output .epub file is missing or empty.", 0

    try:
        with zipfile.ZipFile(epub_path, "r") as zf:
            names = set(zf.namelist())
            if "mimetype" not in names:
                return False, "Missing required 'mimetype' entry in EPUB archive.", 0
            mimetype = zf.read("mimetype").decode("ascii", errors="replace").strip()
            if mimetype != "application/epub+zip":
                return False, f"Invalid EPUB mimetype: {mimetype!r}", 0
            if "META-INF/container.xml" not in names:
                return False, "Missing required 'META-INF/container.xml' in EPUB archive.", 0

            container_root = ET.fromstring(zf.read("META-INF/container.xml"))
            rootfile_path = ""
            for elem in container_root.iter():
                if elem.tag.endswith("rootfile") and elem.attrib.get("full-path"):
                    rootfile_path = elem.attrib["full-path"]
                    break
            if not rootfile_path or rootfile_path not in names:
                return False, f"OPF package document not found in archive: {rootfile_path!r}", 0

            opf_root = ET.fromstring(zf.read(rootfile_path))
            spine_items = [elem for elem in opf_root.iter() if elem.tag.endswith("itemref")]
            if not spine_items:
                return False, "EPUB OPF spine contains zero readable content documents.", 0
            return True, "OK", len(spine_items)
    except (zipfile.BadZipFile, ET.ParseError, KeyError, OSError) as exc:
        return False, f"Invalid EPUB archive: {exc}", 0


def build_export_relative_path(
    export_root: str,
    branch_name: str,
    rel_folder: str,
    tex_stem: str,
    export_layout: str = "mirror",
) -> str:
    if export_layout not in EXPORT_LAYOUTS:
        raise ValueError(f"Unsupported export_layout '{export_layout}'. Expected one of {EXPORT_LAYOUTS}.")

    root_parts = sanitize_rel_parts(export_root) or ["build"]
    safe_stem = sanitize_path_token(tex_stem)

    if export_layout == "mirror":
        folder_parts = sanitize_rel_parts(rel_folder)
        return Path(*root_parts, *folder_parts, f"{safe_stem}.epub").as_posix()

    folder_token = sanitize_path_token(rel_folder)
    filename = f"{folder_token}@{safe_stem}.epub"
    if export_layout == "flat":
        return Path(*root_parts, filename).as_posix()

    branch_token = sanitize_path_token(branch_name or "local")
    return Path(*root_parts, branch_token, filename).as_posix()


def export_built_epub(
    repo_root: Path,
    epub_path: Path,
    export_root: str,
    branch_name: str,
    rel_folder: str,
    tex_stem: str,
    export_layout: str = "mirror",
) -> str:
    rel_export = build_export_relative_path(
        export_root=export_root,
        branch_name=branch_name,
        rel_folder=rel_folder,
        tex_stem=tex_stem,
        export_layout=export_layout,
    )
    direct_dest = repo_root / rel_export
    direct_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(epub_path, direct_dest)

    artifact_dest = repo_root / ARTIFACTS_DIR_NAME / EXPORT_STAGING_SUBDIR / rel_export
    artifact_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(epub_path, artifact_dest)
    return rel_export


def build_pandoc_command(
    input_tex: Path,
    output_epub: Path,
    css_path: Path,
    metadata: dict[str, str],
    bib_files: list[Path],
    resource_dirs: list[Path],
    math_mode: str = "mathml",
) -> list[str]:
    if math_mode not in MATH_MODES:
        raise ValueError(f"Unsupported math_mode '{math_mode}'. Expected one of {MATH_MODES}.")

    cmd = [
        "pandoc",
        str(input_tex),
        "--from=latex",
        "--to=epub3",
        "--toc",
        "--toc-depth=2",
        "--number-sections",
        "--split-level=1",
        f"--css={css_path}",
        f"--metadata=title:{metadata['title']}",
        f"--metadata=lang:{metadata.get('lang', 'en')}",
        "-o",
        str(output_epub),
    ]
    if metadata.get("author"):
        cmd.append(f"--metadata=author:{metadata['author']}")
    if metadata.get("subtitle"):
        cmd.append(f"--metadata=subtitle:{metadata['subtitle']}")

    if math_mode == "mathml":
        cmd.append("--mathml")
    elif math_mode == "webtex":
        cmd.append("--webtex")

    unique_resources = []
    seen_res: set[str] = set()
    for rdir in resource_dirs:
        if rdir.is_dir():
            s = str(rdir.resolve())
            if s not in seen_res:
                seen_res.add(s)
                unique_resources.append(s)
    if unique_resources:
        cmd.append(f"--resource-path={os.pathsep.join(unique_resources)}")

    if bib_files:
        cmd.append("--citeproc")
        for bib in bib_files:
            cmd.append(f"--bibliography={bib.resolve()}")
        cmd.append("--metadata=reference-section-title:References")

    return cmd


def build_single_epub(
    repo_root: Path,
    tex_file: Path,
    css_path: Path,
    branch_name: str,
    export_root: str,
    export_layout: str,
    math_mode: str,
) -> EpubBuildResult:
    rel_tex = tex_file.relative_to(repo_root).as_posix()
    rel_folder = tex_file.parent.relative_to(repo_root).as_posix()
    work_dir = repo_root / ARTIFACTS_DIR_NAME / WORK_SUBDIR / sanitize_path_token(f"{rel_folder}_{tex_file.stem}")
    remove_tree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    media_dir = work_dir / "media"

    preprocessed_tex, metadata, bib_files = preprocess_latex_for_epub(
        tex_file=tex_file,
        repo_root=repo_root,
        media_dir=media_dir,
    )
    staged_tex = work_dir / f"{tex_file.stem}.epub-src.tex"
    staged_tex.write_text(preprocessed_tex, encoding="utf-8")

    raw_epub = work_dir / f"{tex_file.stem}.epub"
    resource_dirs = [tex_file.parent, repo_root / "shared" / "latex", media_dir]
    cmd = build_pandoc_command(
        input_tex=staged_tex,
        output_epub=raw_epub,
        css_path=css_path,
        metadata=metadata,
        bib_files=bib_files,
        resource_dirs=resource_dirs,
        math_mode=math_mode,
    )

    print(f"Building EPUB for `{rel_tex}`...", flush=True)
    print(f"  Running: {' '.join(cmd)}", flush=True)
    proc = subprocess.run(
        cmd,
        cwd=str(tex_file.parent),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )

    stderr_lines = [line.strip() for line in (proc.stderr or "").splitlines() if line.strip()]
    if proc.returncode != 0:
        detail = "\n".join(stderr_lines[-20:]) or (proc.stdout or "").strip() or f"pandoc exited with {proc.returncode}"
        return EpubBuildResult(
            target=rel_tex,
            ok=False,
            message=f"Pandoc failed (code {proc.returncode}): {detail[:400]}",
            warnings=stderr_lines,
        )

    valid, vmsg, chapters = validate_epub_archive(raw_epub)
    if not valid:
        return EpubBuildResult(
            target=rel_tex,
            ok=False,
            message=vmsg,
            warnings=stderr_lines,
        )

    exported_rel = export_built_epub(
        repo_root=repo_root,
        epub_path=raw_epub,
        export_root=export_root,
        branch_name=branch_name,
        rel_folder=rel_folder,
        tex_stem=tex_file.stem,
        export_layout=export_layout,
    )
    return EpubBuildResult(
        target=rel_tex,
        ok=True,
        message=f"OK ({chapters} section(s), {raw_epub.stat().st_size} bytes)",
        output_epub=exported_rel,
        chapter_count=chapters,
        size_bytes=raw_epub.stat().st_size,
        warnings=stderr_lines,
    )


def write_summary(results: list[EpubBuildResult]) -> None:
    lines = [
        "## Build EPUB Summary",
        "",
        "| Target | Status | Exported EPUB | Details |",
        "| :--- | :---: | :--- | :--- |",
    ]
    for r in results:
        status = "PASS" if r.ok else "FAIL"
        epub_cell = f"`{r.output_epub}`" if r.output_epub else "-"
        detail = r.message.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{r.target}` | {status} | {epub_cell} | {detail} |")

    text = "\n".join(lines) + "\n"
    print(text, flush=True)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(text)


def run_build(
    repo_root: Path,
    target_folders: list[str],
    css_path: Path,
    branch_name: str,
    export_root: str,
    export_layout: str,
    math_mode: str,
) -> int:
    if not target_folders:
        print("No target folders to convert to EPUB.")
        return 0

    if not shutil.which("pandoc"):
        print("ERROR: 'pandoc' executable not found on PATH.", file=sys.stderr)
        return 2

    results: list[EpubBuildResult] = []
    for rel_folder in target_folders:
        folder = (repo_root / rel_folder).resolve()
        roots = discover_root_tex_files(folder)
        if not roots:
            results.append(
                EpubBuildResult(
                    target=rel_folder,
                    ok=False,
                    message="No root .tex file (with \\documentclass) found in folder.",
                )
            )
            continue

        # Prefer *main*.tex roots when present (mirrors build_latex.py step3)
        main_roots = [r for r in roots if fnmatch.fnmatch(r.name.lower(), "*main*.tex")]
        build_targets = main_roots or roots

        for root_tex in build_targets:
            res = build_single_epub(
                repo_root=repo_root,
                tex_file=root_tex,
                css_path=css_path,
                branch_name=branch_name,
                export_root=export_root,
                export_layout=export_layout,
                math_mode=math_mode,
            )
            results.append(res)

    write_summary(results)
    return 0 if all(r.ok for r in results) else 1


def run_cleanup(repo_root: Path) -> int:
    work_dir = repo_root / ARTIFACTS_DIR_NAME / WORK_SUBDIR
    remove_tree(work_dir)
    print(f"Cleaned temporary EPUB work directory: {work_dir}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Build EPUB3 archives from LaTeX project folders.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="Convert target LaTeX folder(s) to EPUB3")
    p_build.add_argument("--repo-root", default=".")
    p_build.add_argument("--target-folders-json", required=True)
    p_build.add_argument("--branch-name", default="local")
    p_build.add_argument("--export-root", default="build")
    p_build.add_argument("--export-layout", default="mirror", choices=EXPORT_LAYOUTS)
    p_build.add_argument("--math-mode", default="mathml", choices=MATH_MODES)
    p_build.add_argument("--css-path", default="")

    p_clean = sub.add_parser("cleanup", help="Remove temporary EPUB build files")
    p_clean.add_argument("--repo-root", default=".")

    args = parser.parse_args()
    repo_root = Path(args.repo_root).resolve()

    if args.command == "cleanup":
        return run_cleanup(repo_root)

    try:
        target_folders = json.loads(args.target_folders_json)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"ERROR: Invalid --target-folders-json: {exc}") from exc
    if not isinstance(target_folders, list):
        raise SystemExit("ERROR: --target-folders-json must be a JSON array.")

    default_css = Path(__file__).resolve().parent / "epub.css"
    css_path = Path(args.css_path).resolve() if args.css_path.strip() else default_css

    return run_build(
        repo_root=repo_root,
        target_folders=[str(f) for f in target_folders],
        css_path=css_path,
        branch_name=args.branch_name,
        export_root=args.export_root,
        export_layout=args.export_layout,
        math_mode=args.math_mode,
    )


if __name__ == "__main__":
    sys.exit(main())
