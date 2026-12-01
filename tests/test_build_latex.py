import importlib.util
import pathlib
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "actions" / "build-latex" / "build_latex.py"


def load_module():
    spec = importlib.util.spec_from_file_location("build_latex", str(SCRIPT_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_latex"] = mod
    spec.loader.exec_module(mod)
    return mod


bm = load_module()


class TestBuildLatex(unittest.TestCase):
    def test_root_discovery_and_parent_preamble(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp) / "topics" / "cl" / "latex"
            d.mkdir(parents=True)
            (d / "main.tex").write_text(
                "\\documentclass{article}\n\\newcommand{\\foo}{bar}\n\\begin{document}\n\\input{[P1-01] Intro}\n\\end{document}\n",
                encoding="utf-8",
            )
            (d / "[P1-01] Intro.tex").write_text("\\section{Intro}\n", encoding="utf-8")
            (d / "notes.tex").write_text("\\section{Notes}\n", encoding="utf-8")

            roots = [p.name for p in bm.discover_root_tex_files(d)]
            self.assertEqual(roots, ["main.tex"])

            preamble, src = bm.find_parent_preamble(d / "[P1-01] Intro.tex")
            self.assertIn("main.tex", src)
            self.assertIn("\\newcommand{\\foo}{bar}", preamble)

            fallback_preamble, fallback_src = bm.find_parent_preamble(d / "notes.tex")
            self.assertIn("main.tex", fallback_src)
            self.assertIn("\\documentclass{article}", fallback_preamble)

    def test_collect_build_diagnostics_clean_and_dirty(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            clean_log = t / "clean.log"
            clean_blg = t / "clean.blg"
            clean_log.write_text("This is pdfTeX\nOutput written on main.pdf (3 pages).\n", encoding="utf-8")
            clean_blg.write_text("[100] Biber.pm:131> INFO - This is Biber\n", encoding="utf-8")
            self.assertEqual(bm.collect_build_diagnostics(clean_log, clean_blg), [])

            bad_log = t / "bad.log"
            bad_blg = t / "bad.blg"
            bad_log.write_text(
                "LaTeX Warning: Citation 'missing2025' on page 2 undefined on input line 10.\n"
                "Package biblatex Warning: The following entry could not be found\n"
                "(biblatex)                in the database:\n"
                "(biblatex)                missing2025\n"
                "LaTeX Warning: Reference `fig:x' on page 1 undefined on input line 5.\n"
                "Missing character: There is no ✓ in font ec-lmr12!\n",
                encoding="utf-8",
            )
            bad_blg.write_text(
                "[200] Utils.pm:410> WARN - I didn't find a database entry for 'missing2025' (section 0)\n"
                "[210] BibTeX.pm:150> ERROR - syntax error\n",
                encoding="utf-8",
            )
            diags = bm.collect_build_diagnostics(bad_log, bad_blg)
            self.assertEqual(len(diags), 6)
            self.assertTrue(any("missing2025" in d and "in the database:" in d for d in diags))
            self.assertTrue(any("[Biber WARN]" in d for d in diags))
            self.assertTrue(any("[Biber ERROR]" in d for d in diags))

    def test_export_built_pdf_path_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src_pdf = root / "main-part2.pdf"
            src_pdf.write_bytes(b"%PDF-1.4 dummy")
            rel = bm.export_built_pdf(
                repo_root=root,
                pdf_path=src_pdf,
                export_root="build",
                branch_name="feat/new-branch",
                rel_folder="topics/continual-learning/latex",
                tex_stem="main-part2",
            )
            expected = "build/feat_new-branch/topics_continual-learning_latex@main-part2.pdf"
            self.assertEqual(rel, expected)
            self.assertTrue((root / expected).is_file())
            self.assertTrue((root / ".ci-artifacts" / "pdfs" / expected).is_file())

    def test_export_built_pdf_mirror_and_flat_layouts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src_pdf = root / "main.pdf"
            src_pdf.write_bytes(b"%PDF-1.4 mirror")

            mirror_rel = bm.export_built_pdf(
                repo_root=root,
                pdf_path=src_pdf,
                export_root="build",
                branch_name="master",
                rel_folder="docs/paper",
                tex_stem="main",
                export_layout="mirror",
            )
            self.assertEqual(mirror_rel, "build/docs/paper/main.pdf")
            self.assertTrue((root / ".ci-artifacts" / "pdfs" / mirror_rel).is_file())

            root_mirror_rel = bm.export_built_pdf(
                repo_root=root,
                pdf_path=src_pdf,
                export_root="build",
                branch_name="master",
                rel_folder=".",
                tex_stem="main",
                export_layout="mirror",
            )
            self.assertEqual(root_mirror_rel, "build/main.pdf")

            flat_rel = bm.export_built_pdf(
                repo_root=root,
                pdf_path=src_pdf,
                export_root="build",
                branch_name="master",
                rel_folder="docs/paper",
                tex_stem="main",
                export_layout="flat",
            )
            self.assertEqual(flat_rel, "build/docs_paper@main.pdf")

            with self.assertRaises(ValueError):
                bm.export_built_pdf(
                    repo_root=root,
                    pdf_path=src_pdf,
                    export_root="build",
                    branch_name="master",
                    rel_folder="docs/paper",
                    tex_stem="main",
                    export_layout="unknown",
                )

            with self.assertRaises(ValueError):
                bm.export_built_pdf(
                    repo_root=root,
                    pdf_path=src_pdf,
                    export_root="build",
                    branch_name="master",
                    rel_folder="../escape",
                    tex_stem="main",
                    export_layout="mirror",
                )


if __name__ == "__main__":
    unittest.main()
