import importlib.util
import pathlib
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "actions" / "build-epub" / "build_epub.py"


def load_module():
    spec = importlib.util.spec_from_file_location("build_epub", str(SCRIPT_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_epub"] = mod
    spec.loader.exec_module(mod)
    return mod


be = load_module()


def write_valid_epub(path: pathlib.Path, title: str = "Sample Book", author: str = "Alice", lang: str = "vi") -> None:
    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        "<rootfiles>"
        '<rootfile full-path="EPUB/content.opf" media-type="application/oebps-package+xml"/>'
        "</rootfiles>"
        "</container>"
    )
    content_opf = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{title}</dc:title>"
        f"<dc:creator>{author}</dc:creator>"
        f"<dc:language>{lang}</dc:language>"
        "</metadata>"
        "<manifest>"
        '<item id="ch1" href="ch001.xhtml" media-type="application/xhtml+xml"/>'
        "</manifest>"
        "<spine><itemref idref=\"ch1\"/></spine>"
        "</package>"
    )
    chapter_xhtml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Ch1</title></head>'
        "<body><h1>Chapter 1</h1><p>Hello EPUB3.</p></body></html>"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml)
        zf.writestr("EPUB/content.opf", content_opf)
        zf.writestr("EPUB/ch001.xhtml", chapter_xhtml)


class TestBuildEpub(unittest.TestCase):
    def test_preprocess_expands_inputs_callouts_tables_and_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            proj = root / "docs" / "QML-Basic"
            shared_figs = root / "shared" / "latex" / "figures"
            proj.mkdir(parents=True)
            shared_figs.mkdir(parents=True)
            (shared_figs / "bloch.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (proj / "references.bib").write_text("@article{k2026,title={Demo},doi={10.1000/x}}\n", encoding="utf-8")

            (proj / "01-intro.tex").write_text(
                "\\section{Giới thiệu Qubit}\n"
                "\\begin{morong}{Lưu ý quan trọng}\n"
                "Trạng thái $|\\psi\\rangle = \\alpha|0\\rangle + \\beta|1\\rangle$.\n"
                "\\end{morong}\n"
                "\\begin{vidu}{Cổng Hadamard}\n"
                "Áp dụng cổng $H$.\n"
                "\\end{vidu}\n"
                "\\begin{tabularx}{\\textwidth}{lX}\n"
                "A & B \\\\\n"
                "\\end{tabularx}\n"
                "\\includegraphics[width=0.8\\textwidth]{figures/bloch.png}\n",
                encoding="utf-8",
            )
            (proj / "main.tex").write_text(
                "\\documentclass{aivn_2026}\n"
                "\\AIVNSetTutorialCourse{AI VIET NAM -- QML 2026}\n"
                "\\title{Introduction to Quantum Machine Learning}\n"
                "\\author{Phat-Dat To \\and Alice}\n"
                "\\addbibresource{references.bib}\n"
                "\\newtcolorbox{morong}[1]{title=#1}\n"
                "\\newcommand{\\LessonContents}{\\clearpage\\tableofcontents}\n"
                "\\begin{document}\n"
                "\\AIVNTutorialMakeTitle\n"
                "\\LessonContents\n"
                "\\input{01-intro}\n"
                "\\end{document}\n",
                encoding="utf-8",
            )

            cleaned, meta, bibs = be.preprocess_latex_for_epub(
                tex_file=proj / "main.tex",
                repo_root=root,
                media_dir=root / "media",
            )
            self.assertEqual(meta["title"], "Introduction to Quantum Machine Learning")
            self.assertEqual(meta["author"], "Phat-Dat To, Alice")
            self.assertEqual(meta["subtitle"], "AI VIET NAM -- QML 2026")
            self.assertEqual(meta["lang"], "vi")
            self.assertEqual([b.name for b in bibs], ["references.bib"])

            self.assertIn("\\documentclass{article}", cleaned)
            self.assertNotIn("\\AIVNTutorialMakeTitle", cleaned)
            self.assertNotIn("\\newtcolorbox", cleaned)
            self.assertIn("\\textbf{Lưu ý quan trọng}", cleaned)
            self.assertIn("\\textbf{Ví dụ 1: Cổng Hadamard}", cleaned)
            self.assertIn("\\begin{tabular}{ll}", cleaned)
            self.assertNotIn("tabularx", cleaned)
            self.assertIn("shared/latex/figures/bloch.png", cleaned)

    def test_build_pandoc_command_includes_mathml_citeproc_and_css(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res_dir = root / "shared"
            res_dir.mkdir()
            bib = root / "references.bib"
            bib.write_text("", encoding="utf-8")
            cmd = be.build_pandoc_command(
                input_tex=root / "main.tex",
                output_epub=root / "main.epub",
                css_path=root / "epub.css",
                metadata={"title": "Demo", "author": "Author", "subtitle": "Sub", "lang": "vi"},
                bib_files=[bib],
                resource_dirs=[res_dir],
                math_mode="mathml",
            )
            self.assertEqual(cmd[0], "pandoc")
            self.assertIn("--to=epub3", cmd)
            self.assertIn("--mathml", cmd)
            self.assertIn("--citeproc", cmd)
            self.assertIn("--split-level=1", cmd)
            self.assertTrue(any(arg.startswith("--bibliography=") for arg in cmd))
            self.assertIn("--metadata=lang:vi", cmd)

    def test_validate_epub_archive_valid_and_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            good = t / "good.epub"
            write_valid_epub(good)
            ok, msg, chapters = be.validate_epub_archive(good)
            self.assertTrue(ok, msg)
            self.assertEqual(chapters, 1)

            bad = t / "bad.epub"
            bad.write_bytes(b"not a zip")
            ok_bad, msg_bad, _ = be.validate_epub_archive(bad)
            self.assertFalse(ok_bad)
            self.assertIn("Invalid EPUB", msg_bad)

    def test_export_layout_paths_and_staging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "main.epub"
            write_valid_epub(src)

            rel_mirror = be.export_built_epub(
                repo_root=root,
                epub_path=src,
                export_root="build",
                branch_name="master",
                rel_folder="docs/QML-Basic",
                tex_stem="main",
                export_layout="mirror",
            )
            self.assertEqual(rel_mirror, "build/docs/QML-Basic/main.epub")
            self.assertTrue((root / rel_mirror).is_file())
            self.assertTrue((root / ".ci-artifacts" / "epubs" / rel_mirror).is_file())

            rel_flat = be.build_export_relative_path("build", "master", "docs/QML-Basic", "main", "flat")
            self.assertEqual(rel_flat, "build/docs_QML-Basic@main.epub")

            rel_branch = be.build_export_relative_path("build", "feat/demo", "docs/QML-Basic", "main", "branch")
            self.assertEqual(rel_branch, "build/feat_demo/docs_QML-Basic@main.epub")


if __name__ == "__main__":
    unittest.main()
