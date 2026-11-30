import importlib.util
import pathlib
import sys
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "actions" / "check-references" / "check_references.py"


def load_module():
    spec = importlib.util.spec_from_file_location("check_references", str(SCRIPT_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_references"] = mod
    spec.loader.exec_module(mod)
    return mod


cr = load_module()


SAMPLE_BIB = r"""
% Comment line with @article{ignored, title={Ignored}}
@string{icml = "ICML"}

@article{has_both,
  author = {Author A},
  title  = {{Paper with Nested {Braces}}},
  doi    = {10.1109/TPAMI.2021.3057446},
  url    = {https://example.org/paper\_1}
}

@INPROCEEDINGS {has_doi_only,
  author = {Author B},
  title  = "Quoted title with {braces}",
  doi    = {https://doi.org/10.1145/3735633},
  url    = {}
}

@misc{has_url_only,
  title = {Preprint},
  url   = {\url{https://arxiv.org/abs/2310.06762}}
}

@inproceedings{missing_both,
  author = {Author C},
  title  = {No DOI and No URL},
  year   = {2024}
}
"""


class TestCheckReferences(unittest.TestCase):
    def test_parse_bibtex_entries_handles_edge_cases(self):
        entries = cr.parse_bibtex_entries(SAMPLE_BIB, "references.bib")
        by_key = {e.key: e for e in entries}
        self.assertEqual(set(by_key.keys()), {"has_both", "has_doi_only", "has_url_only", "missing_both"})
        self.assertEqual(by_key["has_both"].doi, "10.1109/TPAMI.2021.3057446")
        self.assertEqual(by_key["has_both"].url, "https://example.org/paper_1")
        self.assertEqual(by_key["has_doi_only"].doi, "https://doi.org/10.1145/3735633")
        self.assertEqual(by_key["has_doi_only"].url, "")
        self.assertEqual(by_key["has_url_only"].url, "https://arxiv.org/abs/2310.06762")
        self.assertEqual(by_key["missing_both"].doi, "")
        self.assertEqual(by_key["missing_both"].url, "")

    def test_audit_and_summary_counts_pass_and_fail(self):
        entries = cr.parse_bibtex_entries(SAMPLE_BIB, "references.bib")

        def fake_doi(val: str) -> tuple[bool, str]:
            norm = cr.normalize_doi(val)
            if norm == "10.1109/TPAMI.2021.3057446":
                return True, "DOI resolved (Handle API)"
            return False, "DOI not found (HTTP 404)"

        def fake_url(val: str) -> tuple[bool, str]:
            if "arxiv.org" in val:
                return True, "HTTP 200"
            return False, "URL inaccessible (HTTP 404)"

        with_ref, without_ref, link_results = cr.audit_entries(
            entries, doi_checker=fake_doi, url_checker=fake_url, max_workers=4
        )
        self.assertEqual(len(with_ref), 3)
        self.assertEqual([e.key for e in without_ref], ["missing_both"])
        self.assertEqual(len(link_results), 4)  # 2 DOIs + 2 URLs

        summary = cr.format_summary(["references.bib"], entries, with_ref, without_ref, link_results)
        self.assertIn("**FAIL**", summary)
        self.assertIn("| Total references | 4 |", summary)
        self.assertIn("| References with `doi` or `url` | 3 (both: 1, `doi` only: 1, `url` only: 1) |", summary)
        self.assertIn("| References missing both `doi` and `url` | **1** |", summary)
        self.assertIn("| Accessible / existed `doi` & `url` | 2 (`doi`: 1, `url`: 1) |", summary)
        self.assertIn("| Inaccessible / missing `doi` & `url` | **2** (`doi`: 1, `url`: 1) |", summary)
        self.assertIn("`missing_both`", summary)
        self.assertIn("`has_doi_only`", summary)
        self.assertIn("`has_both`", summary)

    def test_all_passing_summary(self):
        good_entries = [
            cr.BibEntry("references.bib", "p1", "article", "10.1000/xyz", "https://arxiv.org/abs/1234.5678"),
            cr.BibEntry("references.bib", "p2", "misc", "", "https://github.com/org/repo"),
        ]
        with_ref, without_ref, link_results = cr.audit_entries(
            good_entries,
            doi_checker=lambda _: (True, "DOI resolved (Handle API)"),
            url_checker=lambda _: (True, "HTTP 200"),
        )
        self.assertEqual(without_ref, [])
        self.assertTrue(all(r.ok for r in link_results))
        summary = cr.format_summary(["references.bib"], good_entries, with_ref, without_ref, link_results)
        self.assertIn("**PASS**", summary)


if __name__ == "__main__":
    unittest.main()
