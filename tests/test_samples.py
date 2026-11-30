import importlib.util
import pathlib
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, str(REPO_ROOT / rel_path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


detect = _load("sample_detect", "actions/detect-latex-changes/detect_latex_changes.py")
build_mod = _load("sample_build", "actions/build-latex/build_latex.py")
refs_mod = _load("sample_refs", "actions/check-references/check_references.py")
sync_mod = _load("sample_sync", "actions/sync-overleaf/sync_overleaf.py")


class TestSampleFixtures(unittest.TestCase):
    def test_valid_sample_passes_offline_pipeline_checks(self):
        tex, folders, _ = detect.parse_manual_inputs(
            REPO_ROOT, "samples/latex-valid", "samples/latex-valid/section-intro.tex"
        )
        self.assertEqual(tex, ["samples/latex-valid/section-intro.tex"])
        self.assertEqual(folders, ["samples/latex-valid"])

        sample_dir = REPO_ROOT / "samples" / "latex-valid"
        self.assertEqual([p.name for p in build_mod.discover_root_tex_files(sample_dir)], ["main.tex"])
        preamble, src = build_mod.find_parent_preamble(sample_dir / "section-intro.tex")
        self.assertIn("main.tex", src)
        self.assertIn("sample_style", preamble)

        entries = refs_mod.parse_bibtex_entries(
            (sample_dir / "references.bib").read_text(encoding="utf-8"),
            "samples/latex-valid/references.bib",
        )
        self.assertEqual(len(entries), 2)
        self.assertTrue(all(e.doi and e.url for e in entries))

        with tempfile.TemporaryDirectory() as tmp:
            staged = pathlib.Path(tmp) / "overleaf"
            staged.mkdir()
            copied = sync_mod.stage_overleaf_bundle(
                REPO_ROOT, "samples/latex-valid", "samples/shared/latex", staged
            )
            self.assertIn("main.tex", copied)
            self.assertIn("section-intro.tex", copied)
            self.assertIn("references.bib", copied)
            self.assertIn("shared/latex/sample_style.sty", copied)
            self.assertIn("latexmkrc", copied)
            self.assertNotIn(".latexmkrc", copied)

    def test_invalid_refs_sample_triggers_missing_doi_url_and_bad_links(self):
        sample_dir = REPO_ROOT / "samples" / "latex-invalid-refs"
        self.assertEqual([p.name for p in build_mod.discover_root_tex_files(sample_dir)], ["main.tex"])

        entries = refs_mod.parse_bibtex_entries(
            (sample_dir / "references.bib").read_text(encoding="utf-8"),
            "samples/latex-invalid-refs/references.bib",
        )
        with_ref, without_ref, link_results = refs_mod.audit_entries(
            entries,
            doi_checker=lambda _: (False, "DOI not found (HTTP 404)"),
            url_checker=lambda _: (False, "URL inaccessible (DNS error)"),
        )
        self.assertEqual([e.key for e in without_ref], ["sample_missing_metadata"])
        self.assertEqual([e.key for e in with_ref], ["sample_broken_link"])
        self.assertTrue(all(not r.ok for r in link_results))


if __name__ == "__main__":
    unittest.main()
